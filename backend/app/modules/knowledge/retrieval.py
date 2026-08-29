"""Find the few fragments worth putting in a prompt.

Retrieval runs *before* the model is called and costs nothing: no embedding request,
no classification call, no round trip. Scoring is lexical — TF-IDF over stored chunks
with a crude suffix-stripping stemmer, which is what Russian morphology needs to make
«прайса», «прайсом» and «прайс» the same token.

An embedding index would score better on paraphrase. It would also mean an API call per
upload and per query, a vector column, and a re-index whenever the model changes. For a
few hundred company materials the lexical version answers the same questions for free,
so that is what ships; the seam is :func:`search`, and swapping it later touches nothing
else.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from itertools import zip_longest
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KnowledgeAsset, KnowledgeChunk, KnowledgeDelivery, KnowledgeStatus

#: Words that appear in every request and identify nothing. Kept small on purpose: an
#: aggressive stop list drops real query terms in a language with this much inflection.
STOPWORDS = frozenset(
    """
    и а но или да же ли бы не ни в во на за под над от до из у к ко с со о об про
    для по при без через между это этот эта эти тот та те там тут вот как что чем чего
    кто когда где куда почему зачем такой такая такие есть был была были быть будет
    мы вы они он она оно я ты мне вам нам им его ее их мой ваш наш свой
    the a an and or of to in on for is are was were be been this that with
    """.split()
)

#: Shortest stem that still identifies a word. Below this, «сто» would match half the
#: vocabulary, so an over-stripped token is left alone instead.
MIN_STEM = 4
MIN_TOKEN = 3

#: Inflectional endings stripped to make «прайс», «прайса» and «прайсом» one token.
#: Longest first, so «ами» is tried before «и» — matching the short one first would
#: leave «прайсам» as «прайса» and never meet «прайс».
#:
#: This is deliberately a suffix stripper rather than a real morphological analyser:
#: it needs to be right about the endings a client actually types, and pymorphy-class
#: accuracy would cost a dictionary and a dependency for gains nobody would notice.
SUFFIXES = tuple(
    sorted(
        (
            # adjectives and participles
            "ого", "его", "ому", "ему", "ыми", "ими", "ая", "яя", "ое", "ее", "ые",
            "ие", "ый", "ий", "ым", "им", "ом", "ем", "ой", "ей", "ую", "юю",
            # nouns
            "ами", "ями", "иях", "ах", "ях", "ов", "ев", "ья", "ье", "ам", "ям",
            "ия", "ию", "ии", "а", "я", "ы", "и", "у", "ю", "о", "е", "ь",
            # verbs and verbal nouns
            "ость", "ание", "ения", "ение", "ать", "ять", "еть", "ить", "ует",
            "уют", "ешь", "ишь", "ет", "ут", "ют", "ит", "ят", "ла", "ло", "ли",
            # english
            "ing", "es", "ed", "s",
        ),
        key=len,
        reverse=True,
    )
)

#: Reflexive particles sit outside the ending and come off first.
REFLEXIVE = ("ся", "сь")

#: Concept groups a query is widened with before it is matched.
#:
#: Lexical retrieval matches words, and clients do not use the words a document uses.
#: This was found live: a client asked «сколько по времени?» while the material said
#: «ремонт занимает от 1 до 3 рабочих дней» — no shared token, nothing retrieved, and
#: the model filled the gap by inventing "1-2 часа". Six groups cover the questions
#: every business here actually gets. Expansion only widens the *query*; the extra
#: terms are scored like any other, and IDF keeps a common one from taking over.
#:
#: Every word in a group triggers it; the order *within* a group is emission order, so
#: each leads with the words a document would use ("занимает", "дней") rather than more
#: synonyms of what the client already said ("долго") — those are in the query already.
#:
#: An embedding index would handle this without a list. It would also mean an API call
#: per query and per upload, which is the cost this whole module exists to avoid.
CONCEPTS: tuple[tuple[str, ...], ...] = (
    ("цена", "стоимость", "прайс", "тариф", "расценки", "стоит", "цены", "сколько"),
    ("срок", "занимает", "дней", "часов", "рабочих", "сроки", "время", "времени", "долго"),
    ("адрес", "улица", "офис", "город", "находитесь", "приехать", "где"),
    ("график", "часы", "режим", "понедельник", "суббота", "воскресенье", "выходной", "работаете"),
    ("гарантия", "гарантийный", "возврат", "гарантию"),
    ("доставка", "самовывоз", "курьер", "отправка", "привезти", "доставку"),
)

#: How many stems the SQL prefilter ORs over, split so neither half can starve the
#: other. A whole thread easily yields more than a dozen literal terms, and a single
#: shared budget meant the expansion never reached SQL on exactly the long, chatty
#: conversations it exists for.
CORE_PROBES = 8
EXPANSION_PROBES = 8

#: How many chunks reach the scoring pass. The SQL prefilter narrows first; this is the
#: ceiling that keeps a tenant with a huge library from turning one draft into a scan.
CANDIDATE_LIMIT = 400

#: What a single retrieval may contribute to a prompt.
MAX_FRAGMENTS = 4
MAX_FRAGMENT_CHARS = 600

#: A tag names what a material *is*, so matching one is stronger evidence than matching
#: a word buried in its body.
TAG_BOOST = 3.0
TITLE_BOOST = 2.0

_TOKEN = re.compile(r"[0-9a-zA-Zа-яёА-ЯЁ]+")


@dataclass(slots=True)
class Fragment:
    """One retrieved passage plus the material it came from."""

    asset_id: UUID
    title: str
    kind: str
    tags: list[str]
    content: str
    score: float
    sendable: bool
    send_conditions: str | None
    file_name: str
    media_type: str
    byte_size: int
    already_sent: bool


def stem(word: str) -> str:
    """Strip one reflexive particle and one inflectional ending.

    A stem shorter than :data:`MIN_STEM` is rejected and the longer form kept: cutting
    «стоит» down to «сто» would make it match words it has nothing to do with, and a
    false match in retrieval puts the wrong document in front of the model.
    """
    for particle in REFLEXIVE:
        if word.endswith(particle) and len(word) - len(particle) >= MIN_STEM:
            word = word[: -len(particle)]
            break
    for suffix in SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= MIN_STEM:
            return word[: -len(suffix)]
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase, de-inflect and drop noise. Shared by indexing and querying.

    Both sides must agree exactly: a query stemmed differently from the index matches
    nothing, and the failure is silent — which is why this is one function rather than
    a rule applied in two places.
    """
    tokens = []
    for match in _TOKEN.finditer(str(text or "").lower().replace("ё", "е")):
        word = match.group(0)
        if len(word) < MIN_TOKEN or word in STOPWORDS:
            continue
        tokens.append(stem(word))
    return tokens


def search_text(content: str) -> str:
    """The stored, pre-stemmed projection of a chunk used by the SQL prefilter."""
    return " ".join(tokenize(content))


#: Built once at import: stem -> the stems of its whole concept group, in group order.
_EXPANSION: dict[str, tuple[str, ...]] = {}
for _group in CONCEPTS:
    _stems = tuple(dict.fromkeys(stem(word) for word in _group))
    for _member in _stems:
        _EXPANSION[_member] = _stems


def expand(terms: list[str]) -> list[str]:
    """Add the concept siblings of each query term, literal terms first.

    Siblings are emitted round-robin across the triggered concepts rather than one whole
    group at a time. "Сколько будет стоить и сколько по времени?" triggers both price
    and duration; draining price first filled the prefilter's budget and the duration
    words never reached SQL — which is how a document saying "занимает от 1 до 3 дней"
    stayed invisible to a client asking "сколько по времени".

    Applied to the query only. Expanding the stored index instead would make every price
    list also look like a document about deadlines.
    """
    widened: dict[str, None] = dict.fromkeys(terms)

    groups: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for term in terms:
        siblings = _EXPANSION.get(term)
        if siblings is None or siblings in seen:
            continue
        seen.add(siblings)
        groups.append([sibling for sibling in siblings if sibling not in widened])

    for column in zip_longest(*groups):
        for value in column:
            if value is not None:
                widened.setdefault(value, None)
    return list(widened)


async def search(
    session: AsyncSession,
    organization_id: UUID,
    query: str,
    *,
    contact_id: UUID | None = None,
    limit: int = MAX_FRAGMENTS,
) -> list[Fragment]:
    """Rank knowledge fragments against a query.

    ``contact_id`` does not filter results — an already-sent material may still be worth
    quoting from. It only marks them, so the caller can offer the text while refusing to
    attach the same file twice.
    """
    core = list(dict.fromkeys(tokenize(query)))
    if not core:
        return []
    terms = expand(core)

    # The prefilter probes the client's own words first: an expansion is a guess about
    # what they meant, and a guess must not push a literal term out of the probe set.
    rows = await _candidates(session, organization_id, core, terms)
    if not rows:
        return []

    delivered = await _delivered_assets(session, organization_id, contact_id)
    documents = [f"{chunk.search_text} {_asset_terms(asset)}" for chunk, asset in rows]
    weights = _idf(documents, terms)

    scored: list[Fragment] = []
    for (chunk, asset), document in zip(rows, documents, strict=True):
        score = _score(document, terms, weights)
        score += TAG_BOOST * _overlap(terms, [tag for tag in asset.tags or []])
        score += TITLE_BOOST * _overlap(terms, [asset.title])
        if score <= 0:
            continue
        scored.append(
            Fragment(
                asset_id=asset.id,
                title=asset.title,
                kind=asset.kind,
                tags=list(asset.tags or []),
                content=chunk.content[:MAX_FRAGMENT_CHARS],
                score=round(score, 4),
                sendable=bool(asset.sendable),
                send_conditions=asset.send_conditions,
                file_name=asset.file_name,
                media_type=asset.media_type,
                byte_size=asset.byte_size,
                already_sent=asset.id in delivered,
            )
        )

    scored.sort(key=lambda item: (-item.score, str(item.asset_id)))
    return _one_per_asset(scored, limit)


async def _candidates(
    session: AsyncSession, organization_id: UUID, core: list[str], terms: list[str]
) -> list[tuple[KnowledgeChunk, KnowledgeAsset]]:
    """Narrow to chunks that contain at least one query term, in SQL.

    Only READY materials are considered: a document still being parsed has no text, and
    one that failed has nothing trustworthy to quote.
    """
    stmt = (
        select(KnowledgeChunk, KnowledgeAsset)
        .join(KnowledgeAsset, KnowledgeAsset.id == KnowledgeChunk.asset_id)
        .where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeAsset.status == KnowledgeStatus.READY,
        )
    )
    # A bounded set only: an OR over every token in a long thread degenerates into a
    # full scan, which is the thing this prefilter exists to avoid.
    #
    # Query order decides, not term length: callers put the client's newest message
    # first, so the leading terms are the question being asked rather than the greeting
    # three turns ago. Each half gets its own budget.
    literal = set(core)
    probes = core[:CORE_PROBES] + [
        term for term in terms if term not in literal
    ][:EXPANSION_PROBES]
    stmt = stmt.where(
        or_(*[KnowledgeChunk.search_text.contains(term) for term in probes])
    )
    rows = await session.execute(stmt.limit(CANDIDATE_LIMIT))
    return [(chunk, asset) for chunk, asset in rows]


async def _delivered_assets(
    session: AsyncSession, organization_id: UUID, contact_id: UUID | None
) -> set[UUID]:
    if contact_id is None:
        return set()
    rows = await session.execute(
        select(KnowledgeDelivery.asset_id).where(
            KnowledgeDelivery.organization_id == organization_id,
            KnowledgeDelivery.contact_id == contact_id,
        )
    )
    return set(rows.scalars())


def _asset_terms(asset: KnowledgeAsset) -> str:
    """Title, description and tags participate in matching alongside the body.

    A price list whose rows are bare numbers is findable only through its own metadata,
    which is exactly why the upload form asks for a description.
    """
    return " ".join(
        tokenize(" ".join([asset.title, asset.description or "", *(asset.tags or [])]))
    )


def _idf(documents: list[str], terms: list[str]) -> dict[str, float]:
    """Inverse document frequency, so a term in every chunk stops deciding anything."""
    total = len(documents)
    weights = {}
    for term in terms:
        hits = sum(1 for document in documents if term in document)
        weights[term] = math.log((total + 1) / (hits + 1)) + 1.0
    return weights


def _score(document: str, terms: list[str], weights: dict[str, float]) -> float:
    counts = Counter(document.split())
    length = max(len(counts), 1)
    total = 0.0
    for term in terms:
        frequency = counts.get(term, 0)
        if not frequency:
            continue
        # Sub-linear in frequency: a term repeated forty times in a price list is not
        # forty times better evidence than a term that appears once.
        total += weights[term] * (1 + math.log(frequency)) / math.sqrt(length)
    return total


def _overlap(terms: list[str], values: list[str]) -> float:
    stems = {stem for value in values for stem in tokenize(value)}
    if not stems:
        return 0.0
    return float(len(stems & set(terms)))


def _one_per_asset(fragments: list[Fragment], limit: int) -> list[Fragment]:
    """At most one fragment per material.

    Three passages from the same catalogue crowd out the other materials and tell the
    model the same thing three times.
    """
    seen: set[UUID] = set()
    chosen: list[Fragment] = []
    for fragment in fragments:
        if fragment.asset_id in seen:
            continue
        seen.add(fragment.asset_id)
        chosen.append(fragment)
        if len(chosen) >= limit:
            break
    return chosen


async def sendable_candidates(
    session: AsyncSession,
    organization_id: UUID,
    contact_id: UUID,
    fragments: list[Fragment],
) -> list[Fragment]:
    """The subset of retrieved materials the AI is allowed to offer as an attachment.

    Four conditions, all enforced here rather than asked of the model: the material is
    ready, its owner marked it sendable, its file still exists, and this client has not
    already received it.
    """
    del session, organization_id, contact_id
    return [
        fragment
        for fragment in fragments
        if fragment.sendable and not fragment.already_sent and fragment.byte_size > 0
    ]
