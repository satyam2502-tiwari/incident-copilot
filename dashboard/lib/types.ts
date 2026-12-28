export type CauseCategory =
  | "high_memory"
  | "database_connections"
  | "bad_deployment"
  | "healthy"
  | "unknown";

export interface StepOut {
  tool: string;
  args: Record<string, unknown>;
  result_preview: string;
}

export interface InvestigationOut {
  id: number;
  created_at: string;
  scenario: string;
  alert: string;
  final_answer: string;
  cause_category: string;
  steps: StepOut[];
  stopped_reason: string;
  llm_calls: number | null;
  total_tokens: number | null;
  seconds: number;
}

export interface InvestigateRequest {
  alert: string;
  scenario: string;
}

export interface ScenariosResponse {
  scenarios: string[];
}

export interface ApiErrorPayload {
  detail: string;
}
