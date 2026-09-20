export type PendingAction = {
  id: string;
  version: number;
  toolKey: string;
  riskLevel?: string;
  preview: unknown;
  warnings?: string[];
  expiresAt?: string;
};

export type ToolResult = {
  status: string;
  data?: unknown;
  pending_action_id?: string;
  expected_version?: number;
  preview?: unknown;
  warnings?: string[];
  expires_at?: string;
  risk_level?: string;
  execution_id?: string;
};

export type CommandResult = {
  status: string;
  state: string;
  execution_id: string;
  conversation_id: string;
  question?: string;
  response?: string;
  error?: { code: string; message: string };
  results?: Array<{ tool_key: string; result: ToolResult }>;
};

export type Me = {
  user_id: string;
  membership_id: string;
  organization_id: string;
  permissions: string[];
  roles: string[];
  /** Menu keys this member may open, computed by the backend from their roles. */
  menu?: string[];
};

/* --- Access: people, roles, permissions ------------------------------------ */

export type AccessRoleRef = { id: string; key: string; name: string; rank: number };

export type AccessUser = {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  status: "ACTIVE" | "INVITED" | "DISABLED";
  is_active_user: boolean;
  /** ISO instant, or null when the account has never been signed into. */
  last_login_at: string | null;
  gender: string | null;
  phone: string | null;
  branch_ids: string[];
  roles: AccessRoleRef[];
  /** Returned once, by `POST /access/users`, when the password was generated. */
  generated_password?: string | null;
};

export type AccessUserPage = {
  items: AccessUser[];
  total: number;
  page: number;
  page_size: number;
};

export type AccessRole = {
  id: string;
  key: string;
  name: string;
  rank: number;
  /** Created with the organization, and shown as «Стандартная». It records where
   *  the role came from and confers no immutability: a standard role is edited,
   *  renamed, copied and deleted like any other. */
  is_system: boolean;
  is_active: boolean;
  /** Which preset the role was last filled from, or null for a hand-built one. */
  template: string | null;
  menu_items: string[];
  permissions: string[];
  permission_count: number;
  /** The owner role holds `*`; it is every right rather than a list of them. */
  is_full_access: boolean;
  users: number;
  /** False when this is the last role keeping somebody able to administer the
   *  CRM. Deleting or narrowing it is what the server refuses, so the editor
   *  warns on this rather than letting the save be the first sign of it. */
  removable: boolean;
};

/** One entry in «Шаблон роли» — a starting point, never a grant of its own. */
export type RoleTemplate = {
  key: string;
  label: string;
  description: string;
  /** A stable slug the UI maps to its own icon set. */
  icon: string;
  rank: number;
  menu_items: string[];
  permissions: string[];
};

/** `GET /access/permissions` — what a role can be granted, in readable form. */
export type PermissionCatalog = {
  groups: Array<{
    key: string;
    label: string;
    permissions: Array<{ key: string; label: string }>;
  }>;
  menu: Array<{ key: string; label: string; permission: string }>;
  /** `granted key -> key it cannot work without`, applied on save. */
  implies: Record<string, string>;
  templates: RoleTemplate[];
  /** The rights that together mean "can administer the CRM". The server refuses
   *  a change that would leave nobody holding all of them; the editor warns in
   *  the same terms rather than letting the save be the first sign of it. */
  admin_access: string[];
};

/** `DELETE /access/roles/{id}` — how many people moved, and where to. */
export type RoleDeletion = {
  role_id: string;
  deleted: boolean;
  reassigned: number;
  reassigned_to: string | null;
};

export type OrganizationSummary = {
  id: string;
  name: string;
  country: string;
  city: string;
  timezone: string;
  currency: string;
  business_type: string;
  workspace_profile: "IFLOW" | "ALFA" | "HYBRID";
  telephony?: TelephonySettings;
};

export type TelephonySettings = {
  enabled: boolean;
  ai_enabled: boolean;
  provider: "SIP" | "TWILIO" | "ZADARMA" | "ASTERISK" | "CUSTOM";
  connection_name: string;
  outbound_number: string;
  transfer_number: string;
  active_hours: [number, number] | null;
  max_attempts_per_lead_per_day: number;
  max_call_duration_minutes: number;
  silence_timeout_seconds: number;
  record_calls: boolean;
  announce_ai: boolean;
  voice: "alloy" | "ash" | "ballad" | "coral" | "echo" | "fable" | "onyx" | "nova" | "sage" | "shimmer" | "verse" | "marin" | "cedar";
  recording_notice: string;
};

export type AlfaPerson = {
  id: string;
  external_id: string;
  branch_id: string;
  branch_name: string;
  name: string;
  phones: string[];
  emails: string[];
  addresses: string[];
  websites: string[];
  date_of_birth: string | null;
  gender: string | null;
  note: string | null;
  assigned_id: string | null;
  assigned_name: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type AlfaCustomer = AlfaPerson & {
  kind: "CUSTOMER";
  study_status_id: string | null;
  study_status_name: string | null;
  group_ids: string[];
  group_names: string[];
  teacher_ids: string[];
  teacher_names: string[];
  balance: string | null;
  paid_lesson_count: number | null;
  last_attend_date: string | null;
  next_lesson_date: string | null;
  paid_till: string | null;
  reject_id: string | null;
  reject_name: string | null;
};

export type AlfaLead = AlfaPerson & {
  kind: "LEAD";
  lead_status_ids: string[];
  lead_status_names: string[];
  lead_source_id: string | null;
  lead_source_name: string | null;
  pipeline_id: string | null;
  pipeline_name: string | null;
  reject_id: string | null;
  reject_name: string | null;
};

/** GET /organizations/current/members. Requires `users.read`; a role without it
 *  simply sees no owner names, which the UI degrades to rather than failing. */
export type Member = {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  status: string;
  roles: string[];
};

export type Lead = {
  id: string;
  title: string;
  pipeline_id: string;
  stage_id: string;
  estimated_value: string | null;
  currency: string | null;
  notes: string | null;
  source: string | null;
  contact_id: string | null;
  company_id?: string | null;
  responsible_membership_id: string | null;
  status: string;
  custom_data: Record<string, unknown>;
  ai_paused: boolean;
  next_touch_at: string | null;
  first_touch_pending: boolean;
  touch_status: string | null;
  touch_reason?: string | null;
  /** Last outbound / inbound message, projected from the autopilot state row. */
  last_touch_at?: string | null;
  last_incoming_at?: string | null;
  created_at: string;
  updated_at: string;
  version: number;
};

export type Contact = {
  id: string;
  first_name: string;
  last_name: string | null;
  phone: string | null;
  email: string | null;
  whatsapp: string | null;
  telegram: string | null;
  instagram: string | null;
  /** ISO date, `YYYY-MM-DD`. Added in migration 0020. */
  birth_date?: string | null;
  gender?: string | null;
  /** Set when the client is an organization — the "юр. лицо" case. */
  company_id?: string | null;
  responsible_membership_id?: string | null;
  custom_data?: Record<string, unknown>;
};

/** GET /companies. The «Юр. лица» a contact can be filed under. */
export type Company = {
  id: string;
  name: string;
  website: string | null;
  phone: string | null;
  email: string | null;
  responsible_membership_id: string | null;
};

export type ClientWorkspace = {
  lead: Lead;
  contact: Contact | null;
  messages: Array<{
    id: string;
    direction: "IN" | "OUT";
    body: string;
    occurred_at: string;
  }>;
  activities: Array<{
    id: string;
    type: string;
    payload: Record<string, unknown>;
    occurred_at: string;
  }>;
  audit: Array<{
    id: string;
    action: string;
    reason: string | null;
    timestamp: string;
  }>;
  touch: LeadTouch;
};

export type LeadTouch = {
  schedule_reason?: string | null;
  waiting_for_reply?: boolean;
  next_after_send_days?: number | null;
  reminders_sent?: number;
  reminder_limit?: number;
  followup_plan?: {
    mode?: string;
    intervals_days?: number[];
    completed?: number;
    final_wait_days?: number;
    delete_after?: boolean;
    awaiting_delete?: boolean;
    after_wait_action?: "stage_interval" | "progressive";
    transition_error?: string;
  };
  first_touch_pending: boolean;
  first_touch_at: string | null;
  scheduled_for: string | null;
  next_attempt_at: string | null;
  touch_status: string;
  schedule_source: string;
  touch_sequence_step: number;
  retry_count: number;
  last_touch_at: string | null;
  last_touch_error: string | null;
  attention_required: boolean;
  attention_reason: string | null;
  overdue_days: number;
};

export type Stage = {
  id: string;
  pipeline_id: string;
  name: string;
  position: number;
  probability: number;
  type: string;
  settings: Record<string, unknown>;
};

// --- Stage agent configuration (autopilot) ---------------------------------------
// Mirrors backend/app/modules/pipelines/stage_config.py. Stored under
// stage.settings.ai; read via GET /pipelines/agent-config/vocabulary.

export type FactScope = "organization" | "contact" | "lead";

export type ScenarioAction =
  | "reply"
  | "send_template"
  | "reply_stop"
  | "stop"
  | "silent"
  | "defer"
  | "dont_rush"
  | "progressive"
  | "handoff";

export type ScheduleMode =
  "preserve" | "defer" | "stop" | "after_attachment" | "exact_time";

export type RequiredField = {
  key: string;
  label: string;
  scope: FactScope;
  question: string;
  question_key: string;
  priority: number;
  accept_inferred: boolean;
  min_confidence: number;
  clarify_conflict: boolean;
  askable: boolean;
};

export type ScenarioSchedule = {
  mode: ScheduleMode;
  delay_value: number | null;
  delay_unit: "minutes" | "hours" | "days" | null;
  sequence: number[];
};

export type ScenarioRule = {
  trigger: string;
  event_description?: string;
  action: ScenarioAction;
  next_action?: ScenarioNextAction;
  after_wait_action?: "stage_interval" | "progressive";
  template: string | null;
  target_stage: string | null;
  schedule: ScenarioSchedule;
  instruction: string;
};

export type ScenarioNextAction =
  | "after_delay"
  | "stage_interval"
  | "progressive"
  | "transition"
  | "stop"
  | "client_time";

export type FollowupDefaults = {
  followup_delay_minutes: number;
  progressive_intervals_days: number[];
};

export type TransitionRules = {
  require_all_fields: boolean;
  on_complete: "next" | "stay" | "manual";
  target_stage: string | null;
  require_confirmation: boolean;
};

export type TouchPolicy = {
  enabled: boolean;
  delay_hours: number;
  sequence_days: number[];
  max_touches: number;
  quiet_hours: [number, number] | null;
  stop_after_max: boolean;
};

export type StageAgentConfig = {
  version: number;
  ai_enabled: boolean;
  questions_enabled: boolean;
  goal: string;
  strategy_steps: string[];
  required_fields: RequiredField[];
  scenarios: ScenarioRule[];
  transition: TransitionRules;
  touch: TouchPolicy;
};

export type StageVocabulary = {
  version: number;
  settings_key: string;
  scopes: Array<{ value: FactScope; outlives_deal: boolean }>;
  actions: Array<{ value: ScenarioAction; sends_message: boolean }>;
  schedule_modes: ScheduleMode[];
  delay_units: string[];
  triggers: Array<{ value: string; safety: boolean; priority: string }>;
  custom_trigger_pattern: string;
  on_complete: Array<"next" | "stay" | "manual">;
  defaults: StageAgentConfig;
  stage_presets?: Array<{
    name: string;
    type: string;
    probability: number;
    ai: StageAgentConfig;
  }>;
  limits: {
    strategy_steps: number;
    required_fields: number;
    scenarios: number;
    goal_length: number;
    question_length: number;
  };
};

export type Pipeline = {
  id: string;
  name: string;
  entity_type: string;
  settings: Record<string, unknown>;
  stages: Stage[];
};

export type Transition = {
  id: string;
  pipeline_id: string;
  source_stage_id: string;
  target_stage_id: string;
  enabled: boolean;
};

export type MessageThread = {
  contact_id: string;
  name: string;
  phone: string | null;
  channel: string;
  last_message: string;
  last_direction: "IN" | "OUT";
  last_occurred_at: string | null;
  needs_reply: boolean;
};

export type ThreadMessage = {
  id: string;
  channel: string;
  direction: "IN" | "OUT";
  body: string;
  media_type: "voice" | null;
  occurred_at: string | null;
};

export type ThreadDetail = {
  contact: {
    id: string;
    name: string;
    phone: string | null;
    instagram?: string | null;
    lead_id?: string | null;
  };
  messages: ThreadMessage[];
  reply_channel: "whatsapp" | "instagram";
};

export type Integration = {
  id: string;
  provider: string;
  status: "CONNECTED" | "DISCONNECTED" | "ERROR";
  credential_ref: string | null;
  config: {
    base_url?: string;
    session?: string;
    phone?: string;
    push_name?: string;
    account_id?: string;
    username?: string;
    name?: string;
    api_version?: string;
  };
  last_error: string | null;
};

/** The webhook token is returned only by the connect call and never read back. */
export type WahaConnected = {
  integration: Integration;
  webhook_path: string;
  webhook_token: string;
};

export type WahaQrResponse = {
  session: string;
  qr_image?: string | null;
  status: string;
};

export type WahaQrSessionStatus = {
  status: string;
  ok: boolean;
  phone?: string | null;
  push_name?: string | null;
  integration?: Integration | null;
};

export type Lesson = {
  id: string;
  name: string;
  topic: string | null;
  lesson_date: string;
  time_from: string;
  time_to: string;
  status: string;
  subject_name: string | null;
  room_name: string | null;
  teacher_names: string[];
  /** Native teacher identifiers let the calendar use the teacher's colour even
   * when two people share the same display name. */
  teacher_ids: string[];
  /** AlfaCRM teacher IDs. They distinguish teachers whose display names match. */
  teacher_external_ids: string[];
  group_names: string[];
  customer_names: string[];
  note: string | null;
  external_source: string | null;
  external_id: string | null;
  branch_external_id: string | null;
};

export type AlfaCRMImportResult = {
  branches: Array<{ id: number | string; name: string }>;
  counts: Record<string, number>;
  errors: string[];
  imported_at: string;
};

export type AlfaCRMImportJob = {
  id: string;
  status:
    "QUEUED" | "RUNNING" | "COMPLETED" | "COMPLETED_WITH_WARNINGS" | "FAILED";
  progress_current: number;
  progress_total: number;
  progress_percent: number;
  current_section: string | null;
  branches: Array<{ id: number | string; name: string }>;
  counts: Record<string, number>;
  errors: string[];
  started_at: string | null;
  finished_at: string | null;
};

export type OrganizationBranch = { id: string; name: string };

/* --- Teachers -------------------------------------------------------------- */

export type TeacherContactKind =
  "mobile" | "whatsapp" | "work" | "email" | "telegram";

export type TeacherContact = {
  id?: string;
  kind: TeacherContactKind;
  value: string;
  note: string | null;
};

export type TeacherStatus = "ACTIVE" | "INACTIVE" | "ARCHIVED";

export type Teacher = {
  id: string;
  full_name: string;
  birth_date: string | null;
  gender: string | null;
  /** What the teacher is qualified to teach — AlfaCRM's `teacher-to-skill`. */
  qualification: string | null;
  /** AlfaCRM's `avatar_url`. A hosted URL; this product stores no files. */
  avatar_url: string | null;
  /** AlfaCRM's `e_date` — when the teacher joined. */
  hired_at: string | null;
  note: string | null;
  responsible_membership_id: string | null;
  status: TeacherStatus;
  /** Hex, used to tell one teacher's lessons from another's in a schedule. */
  color: string | null;
  branch_ids: string[];
  external_source: string | null;
  external_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  contacts: TeacherContact[];
};

/** `GET /teachers/{id}` — the list row plus what only the card needs. */
export type TeacherDetail = Teacher & { upcoming_lessons: TeacherLesson[] };

export type TeacherLesson = {
  id: string;
  name: string;
  lesson_date: string;
  time_from: string;
  time_to: string;
  status: string;
  subject_name: string | null;
  room_name: string | null;
  group_names: string[];
  customer_names: string[];
};

/** `GET /teachers` — one page, and the total the pager needs. */
export type TeacherPage = {
  items: Teacher[];
  total: number;
  page: number;
  page_size: number;
};

/** `GET /teachers/branches`. Empty until the organization imports its branches. */
export type Branch = { id: string; name: string; provider: string };

export type EducationRecord = {
  id: string;
  external_id: string;
  branch_external_id: string;
  entity_type: string;
  data: Record<string, unknown>;
  display?: Record<string, unknown>;
  updated_at: string | null;
};

export type InstagramConnected = {
  integration: Integration;
  webhook_path: string;
  verify_token: string;
};

export type FinanceKind =
  | "PAYMENT"
  | "ACCOUNT"
  | "PAYMENT_TYPE"
  | "ITEM"
  | "ITEM_CATEGORY"
  | "DISCOUNT"
  | "BONUS";

export type FinanceRecord = {
  id: string;
  kind: FinanceKind;
  source: "IFLOW" | "ALFACRM";
  external_id: string | null;
  branch_external_id: string | null;
  name: string;
  occurred_on: string | null;
  amount: string | null;
  customer_external_id: string | null;
  customer_name: string | null;
  status: string;
  note: string | null;
  payload: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
};

export type FinancePage = {
  items: FinanceRecord[];
  total: number;
  page: number;
  page_size: number;
};

export type FinanceSummary = {
  income: string;
  expense: string;
  net: string;
  payments: number;
};

export type PassKind = "SUBSCRIPTION" | "TARIFF";

export type PassRecord = {
  id: string;
  kind: PassKind;
  source: "IFLOW" | "ALFACRM";
  external_id: string | null;
  branch_external_id: string | null;
  name: string;
  customer_external_id: string | null;
  customer_name: string | null;
  tariff_external_id: string | null;
  start_date: string | null;
  end_date: string | null;
  price: string | null;
  lesson_limit: number | null;
  lessons_used: number;
  balance: string | null;
  status: string;
  note: string | null;
  payload: Record<string, unknown>;
};

export type PassPage = {
  items: PassRecord[];
  total: number;
  page: number;
  page_size: number;
};

export type PassSummary = {
  active: number;
  expiring: number;
  expired: number;
  total: number;
};

/** One uploaded company material. `text_length` stands in for the extraction itself:
 *  returning every material's full text on a list request would be megabytes. */
export type KnowledgeAsset = {
  id: string;
  title: string;
  description: string | null;
  kind: string;
  media_type: string;
  file_name: string;
  byte_size: number;
  status: "PROCESSING" | "READY" | "FAILED";
  error: string | null;
  tags: string[];
  sendable: boolean;
  auto_attach_first_contact: boolean;
  send_conditions: string | null;
  uploaded_by: string | null;
  uploaded_at: string;
  processed_at: string | null;
  text_length: number;
  chunk_count: number;
  version: number;
};

export type KnowledgeMeta = {
  extensions: string[];
  accept: string;
  kinds: string[];
  limits_mb: Record<string, number>;
  suggested_tags: string[];
};

/** A batch upload reports per file: one rejected video must not discard the rest. */
export type KnowledgeUploadResult = {
  file_name: string;
  status: "accepted" | "rejected";
  asset: KnowledgeAsset | null;
  error: string | null;
};

export type DraftAttachment = {
  id: string;
  title: string;
  file_name: string;
  media_type: string;
  kind: string;
  byte_size: number;
  reason: string;
};

/** NEW - no history yet; REPLY - the client wrote last; AWAITING - we did. */
export type ConversationState = "NEW" | "REPLY" | "AWAITING";

export type MessageDraft = {
  conversation_state: ConversationState;
  message: string;
  attachments: DraftAttachment[];
  reason: string;
  should_send: boolean;
  warning: string | null;
  usage: {
    messages_used: number;
    summary_used: boolean;
    /** Knowledge fragments in the prompt, and how many of those could be attached. */
    fragments_used: number;
    attachments_offered: number;
    prompt_chars: number;
  };
};

/** Staging a send returns a pending action; it is confirmed through the HITL route. */
export type OutreachStaged = {
  status: string;
  pending_action_id: string | null;
  expected_version: number | null;
  preview: Record<string, unknown> | null;
  warnings: string[];
  expires_at: string | null;
};
