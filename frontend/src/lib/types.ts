export type RoleType = "admin" | "editor" | "viewer";

export type RerankStatus = "cohere" | "fallback_rrf" | "cache";

export type DocumentStatus = "QUEUED" | "PROCESSING" | "READY" | "FAILED";

export interface HealthResponse {
  status: string;
}

export interface TenantInfo {
  id: string;
  name: string;
  slug: string;
  max_docs: number;
  created_at: string;
}

export interface UserInfo {
  id: string;
  tenant_id: string;
  email: string;
  role: RoleType;
  acl_groups: string[];
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: UserInfo;
  tenant: TenantInfo;
}

export interface MeResponse {
  user: UserInfo;
  tenant: TenantInfo;
}

export interface DemoPersonaInfo {
  role: RoleType;
  email: string;
  acl_groups: string[];
}

export interface DemoTenantInfo {
  name: string;
  slug: string;
  personas: DemoPersonaInfo[];
}

export interface RegisterRequest {
  tenant_name: string;
  tenant_slug: string;
  email: string;
  password: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface DemoSwitchRequest {
  tenant_slug: string;
  role: RoleType;
}

export interface DocumentResponse {
  id: string;
  tenant_id: string;
  uploaded_by: string | null;
  title: string;
  r2_key: string;
  file_hash: string;
  acl_groups: string[];
  status: DocumentStatus | string;
  chunk_count: number;
  error_message: string | null;
  deleted_at: string | null;
  created_at: string;
}

export interface DocumentListResponse {
  documents: DocumentResponse[];
  total: number;
}

export interface DocumentAclUpdateRequest {
  acl_groups: string[];
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequest {
  query: string;
  history: ChatMessage[];
  top_k?: number;
}

export interface RetrievedChunk {
  chunk_id: string;
  parent_id: string;
  doc_id: string;
  section_title: string | null;
  page_number: number | null;
  content: string;
  parent_content: string | null;
  dense_rank: number | null;
  sparse_rank: number | null;
  rrf_score: number;
  rerank_score: number | null;
}

export interface PipelineTrace {
  cache_hit: boolean;
  cache_key: string | null;
  rewritten_query: string;
  rerank_status: RerankStatus;
  dense_candidates: number;
  sparse_candidates: number;
  rrf_candidates: number;
  timings_ms: Record<string, number>;
}

export interface ChatResponse {
  answer: string;
  citations: RetrievedChunk[];
  trace: PipelineTrace;
}

export interface StreamTraceEvent {
  trace: PipelineTrace;
  citations: RetrievedChunk[];
}

export interface StreamTokenEvent {
  text: string;
}

export interface StreamDoneEvent {
  answer: string;
  trace: PipelineTrace;
}

export interface StreamErrorEvent {
  detail?: string;
  message?: string;
}

export interface StageLatencyWaterfall {
  embed_ms: number;
  search_ms: number;
  rerank_ms: number;
  llm_ms: number;
  total_ms: number;
}

export interface TenantMetricsResponse {
  tenant_id: string;
  active_documents: number;
  max_docs: number;
  parent_chunks: number;
  active_child_chunks: number;
  total_queries: number;
  cache_hits: number;
  cache_hit_rate: number;
  rerank_fallbacks: number;
  rerank_fallback_rate: number;
  estimated_prompt_tokens: number;
  estimated_completion_tokens: number;
  avg_latency_ms: StageLatencyWaterfall;
}
