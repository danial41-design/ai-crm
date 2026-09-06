"use client";

import { Section } from "./Section";
import { AICore } from "./AICore";

/**
 * Channels are stated honestly: WhatsApp through WAHA is the integration that
 * exists today, voice arrives on the same channel and is transcribed, and the
 * rest is architecture — labelled as such rather than implied.
 */
const CHANNELS = [
  { name: "WhatsApp / WAHA", state: "Подключено", live: true, a: -90 },
  { name: "Голосовые сообщения", state: "Транскрибация", live: true, a: -30 },
  { name: "Telegram", state: "Архитектура", live: false, a: 30 },
  { name: "Email", state: "Архитектура", live: false, a: 90 },
  { name: "Веб-чат", state: "Архитектура", live: false, a: 150 },
  { name: "Свой канал", state: "Через адаптер", live: false, a: 210 },
];

const R = 42; // percent of the ring box

export function Omnichannel() {
  return (
    <Section id="ai" labelledBy="if-omni-title" className="if-omni">
      <div className="if-omni__grid">
        <div className="if-head" data-r>
          <p className="if-eyebrow">Омниканальность</p>
          <h2 className="if-h2" id="if-omni-title">
            Все диалоги.
            <br />
            Один <span className="if-cy">интеллект</span>.
          </h2>
          <p className="if-lead">
            Входящие сообщения и голосовые попадают в один поток: расшифровка, разбор, ответ и
            запись в CRM происходят в общем контексте клиента.
          </p>
          <p className="if-body if-omni__note">
            Сегодня рабочая интеграция — WhatsApp через WAHA. Остальные каналы подключаются
            адаптерами: слой каналов отделён от AI-оркестратора.
          </p>
        </div>

        <div className="if-omni__stage" data-r>
          <div className="if-omni__orbit">
            <img
              className="if-omni__plate"
              src="/iflow/network.webp"
              alt=""
              aria-hidden="true"
              width={1180}
              height={659}
              loading="lazy"
              decoding="async"
            />
            <div className="if-omni__ring" aria-hidden="true">
              {CHANNELS.map((c) => {
                const rad = (c.a * Math.PI) / 180;
                return (
                  <span
                    key={c.name}
                    className={`if-omni__chip${c.live ? " is-live" : ""}`}
                    style={{
                      left: `${50 + Math.cos(rad) * R}%`,
                      top: `${50 + Math.sin(rad) * R}%`,
                    }}
                  >
                    <span className="if-chip__dot" />
                    <b>{c.name}</b>
                    <i>{c.state}</i>
                  </span>
                );
              })}
            </div>
            <AICore size="min(38vw, 19rem)" particles={22} className="if-omni__core" />
          </div>

          <ul className="if-omni__list">
            {CHANNELS.map((c) => (
              <li key={c.name} className={c.live ? "is-live" : undefined}>
                <span className="if-chip__dot" aria-hidden="true" />
                <b>{c.name}</b>
                <i>{c.state}</i>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Section>
  );
}
