/**
 * API contract shared by the KnowFlow AI web app.
 *
 * The backend is Python (FastAPI + Pydantic), so these types mirror its response schemas
 * by hand; the API test suite pins the same shapes on the server side.
 */

/** Machine-readable error codes returned in `error.code`. */
export const ERROR_CODES = [
  "BAD_REQUEST",
  "UNAUTHENTICATED",
  "FORBIDDEN",
  "NOT_FOUND",
  "METHOD_NOT_ALLOWED",
  "CONFLICT",
  "PAYLOAD_TOO_LARGE",
  "UNSUPPORTED_MEDIA_TYPE",
  "VALIDATION_ERROR",
  "RATE_LIMITED",
  "SERVICE_UNAVAILABLE",
  "INTERNAL_ERROR",
  // Phase 2
  "CSRF_FAILED",
  "INVALID_CREDENTIALS",
  "INVALID_TOKEN",
  "ALREADY_VERIFIED",
  "EMAIL_NOT_VERIFIED",
  "WORKSPACE_NOT_FOUND",
  "MEMBER_NOT_FOUND",
  "SLUG_TAKEN",
  "LAST_OWNER",
  "ALREADY_MEMBER",
  "INVITATION_NOT_FOUND",
  "INVITATION_EXPIRED",
  "WRONG_PASSWORD",
  // Phase 3
  "INVALID_FILE",
  "COLLECTION_NOT_FOUND",
  "COLLECTION_NAME_TAKEN",
  "DOCUMENT_NOT_FOUND",
  "DUPLICATE_DOCUMENT",
  "ALREADY_PROCESSING",
  "STORAGE_UNAVAILABLE",
  "FILE_NOT_FOUND",
  "CHUNK_NOT_FOUND",
  // Phase 4
  "CONVERSATION_NOT_FOUND",
  "MESSAGE_NOT_FOUND",
  "AI_RATE_LIMITED",
  "AI_TIMEOUT",
  "AI_UNAVAILABLE",
  "AI_NOT_CONFIGURED",
  "AI_REJECTED",
  "AI_PROVIDER_ERROR",
] as const;

export type KnownErrorCode = (typeof ERROR_CODES)[number];

export interface ApiErrorDetail {
  field: string;
  location: string;
  message: string;
}

/** Every non-2xx response from the API has this body. */
export interface ApiErrorBody {
  error: {
    /** One of ERROR_CODES, or a feature-specific code such as "WORKSPACE_EXISTS". */
    code: string;
    message: string;
    request_id: string | null;
    details?: ApiErrorDetail[];
  };
}

export function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const error = (value as { error: unknown }).error;
  return (
    typeof error === "object" &&
    error !== null &&
    typeof (error as { code?: unknown }).code === "string" &&
    typeof (error as { message?: unknown }).message === "string"
  );
}

/** GET /api/health */
export interface LivenessResponse {
  status: "ok";
  service: string;
  version: string;
}

export type CheckStatus = "ok" | "error";

export interface CheckResult {
  status: CheckStatus;
  detail: string | null;
}

/** GET /api/health/ready (HTTP 200 when ok, 503 when degraded; same body shape). */
export interface ReadinessResponse {
  status: "ok" | "degraded";
  checks: {
    database: CheckResult;
    pgvector: CheckResult;
    migrations: CheckResult;
  };
}

export const READINESS_CHECK_LABELS: Record<keyof ReadinessResponse["checks"], string> = {
  database: "PostgreSQL database",
  pgvector: "pgvector extension",
  migrations: "Database migrations",
};

export const REQUEST_ID_HEADER = "X-Request-ID";

// ---------------------------------------------------------------- Phase 2: auth & workspaces

export const WORKSPACE_ROLES = ["owner", "admin", "member"] as const;
export type WorkspaceRole = (typeof WORKSPACE_ROLES)[number];
export type InvitableRole = Exclude<WorkspaceRole, "owner">;

const ROLE_RANK: Record<WorkspaceRole, number> = { member: 1, admin: 2, owner: 3 };

/** Mirrors the server's rule (UI hints only; the API enforces it). */
export function hasRole(role: WorkspaceRole, minimum: WorkspaceRole): boolean {
  return ROLE_RANK[role] >= ROLE_RANK[minimum];
}

export const PASSWORD_MIN_LENGTH = 12;
export const PASSWORD_MAX_LENGTH = 128;

export interface UserOut {
  id: string;
  email: string;
  display_name: string;
  email_verified: boolean;
}

export interface WorkspaceMembershipOut {
  id: string;
  name: string;
  slug: string;
  role: WorkspaceRole;
}

/** GET /api/auth/session, POST /api/auth/login */
export interface SessionOut {
  user: UserOut;
  workspaces: WorkspaceMembershipOut[];
  csrf_token: string;
}

export interface MessageOut {
  message: string;
}

export interface WorkspaceOut {
  id: string;
  name: string;
  slug: string;
  role: WorkspaceRole;
  member_count: number;
  is_demo: boolean;
  created_at: string;
}

export interface MemberOut {
  user_id: string;
  email: string;
  display_name: string;
  role: WorkspaceRole;
  joined_at: string;
}

export interface InvitationOut {
  id: string;
  email: string;
  role: WorkspaceRole;
  status: "pending" | "accepted" | "rejected" | "revoked";
  invited_by: string | null;
  created_at: string;
  expires_at: string;
}

export interface MyInvitationOut {
  id: string;
  workspace: { id: string; name: string };
  role: WorkspaceRole;
  invited_by: string | null;
  expires_at: string;
}

export interface MyInvitationsOut {
  email_verified: boolean;
  invitations: MyInvitationOut[];
}

// ---------------------------------------------------------------- Phase 3: collections & documents

export type CollectionAccess = "manager" | "editor" | "viewer";
export type CollectionRole = "editor" | "viewer";

export interface CollectionOut {
  id: string;
  name: string;
  description: string | null;
  access: CollectionAccess;
  document_count: number;
  created_at: string;
}

export interface CollectionMemberOut {
  user_id: string;
  display_name: string;
  email: string;
  role: CollectionRole;
}

export const DOCUMENT_STATUSES = ["uploaded", "queued", "processing", "indexed", "failed"] as const;
export type DocumentStatus = (typeof DOCUMENT_STATUSES)[number];

/** True while the worker still has something to do for a document. */
export function isProcessing(status: DocumentStatus): boolean {
  return status === "uploaded" || status === "queued" || status === "processing";
}

/** Extensions the API accepts; it also checks the file's real content. */
export const UPLOAD_EXTENSIONS = [".pdf", ".docx", ".txt", ".md", ".markdown"] as const;

export interface DocumentOut {
  id: string;
  collection_id: string;
  collection_name: string;
  title: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  status: DocumentStatus;
  error_message: string | null;
  page_count: number | null;
  chunk_count: number;
  uploaded_by: string | null;
  created_at: string;
  indexed_at: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
}

export interface PassageOut {
  id: string;
  index: number;
  page_number: number | null;
  section: string | null;
  text: string;
}

// ---------------------------------------------------------------- Phase 4: assistant

export interface CitationOut {
  /** Matches `[n]` in the answer text. */
  number: number;
  document_id: string;
  document_title: string;
  chunk_id: string;
  page_number: number | null;
  section: string | null;
  excerpt: string;
  similarity: number | null;
  links: { app: string; document: string; passage: string | null; download: string };
}

export type FeedbackRating = "positive" | "negative";

export interface FeedbackOut {
  rating: FeedbackRating;
  comment: string | null;
}

export interface ChatMessageOut {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: CitationOut[];
  outcome: "answered" | "insufficient" | null;
  model: string | null;
  withheld: boolean;
  feedback: FeedbackOut | null;
  created_at: string;
}

export interface ConversationOut {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailOut extends ConversationOut {
  messages: ChatMessageOut[];
}

export interface AskOut {
  conversation: ConversationOut;
  question: ChatMessageOut;
  answer: ChatMessageOut;
}

export interface AiStatusOut {
  /** live: real provider configured. demo: built-in test provider. unavailable: no API key. */
  mode: "live" | "demo" | "unavailable";
  provider: string;
  generation_model: string;
  embedding_model: string;
}

// ---------------------------------------------------------------- Phase 5: quality & operations

export interface FeedbackEntryOut {
  id: string;
  rating: FeedbackRating;
  comment: string | null;
  user: string;
  conversation_id: string;
  message_id: string;
  question: string;
  answer: string;
  updated_at: string;
}

export interface AdminOverviewOut {
  window_days: number;
  documents: {
    total: number;
    by_status: Record<DocumentStatus, number>;
    passages: number;
    storage_bytes: number;
  };
  processing: {
    jobs_by_status: Partial<Record<"queued" | "running" | "succeeded" | "dead", number>>;
    jobs_retried: number;
    recent_failures: { id: string; title: string; error_message: string | null; updated_at: string }[];
  };
  usage: {
    questions: number;
    answered: number;
    insufficient: number;
    active_people: number;
    input_tokens: number;
    output_tokens: number;
    by_day: { day: string; questions: number }[];
    retrieval_p50_ms: number | null;
    retrieval_p95_ms: number | null;
  };
  ai: { operation: string; calls: number; failures: number; p50_ms: number; p95_ms: number }[];
  feedback: { positive: number; negative: number };
}

export interface EvaluationOut {
  id: string;
  dataset_version: string;
  provider: string;
  generation_model: string;
  embedding_model: string;
  question_count: number;
  recall_at_k: number;
  mrr: number;
  metrics: { deterministic: Record<string, number | null>; model_based: Record<string, number | null>; k?: number };
  created_at: string;
}
