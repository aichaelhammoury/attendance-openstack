// Types repris des contrats T04 (docs/T04-microservices/openapi).

export type Role = 'teacher' | 'admin' | 'service';

/** auth-service : User */
export interface User {
  id: string;
  username: string;
  name?: string;
  email?: string;
  roles: Role[];
}

/** auth-service : TokenPair (réponse de POST /login et /refresh) */
export interface TokenPair {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token: string;
  user: User;
}

/** student-service : Module */
export interface Module {
  id: string;
  code: string;
  name: string;
  teacher_id: string;
  academic_year: string;
}

export type SessionStatus = 'OPEN' | 'PROCESSING' | 'READY' | 'FAILED';

/** attendance-service : Session */
export interface Session {
  id: string;
  module_id: string;
  module_code?: string;
  date: string;
  start_time: string;
  end_time?: string;
  room?: string;
  teacher_id: string;
  status: SessionStatus;
  official_list_version: number;
  photo_count: number;
  created_at: string;
}

export type PhotoStatus = 'UPLOADED' | 'STORED' | 'RECOGNIZED' | 'FAILED';

/** attendance-service : ClassPhoto */
export interface ClassPhoto {
  id: string;
  session_id: string;
  status: PhotoStatus;
  swift_container?: string | null;
  object_name?: string | null;
  size_bytes: number;
  checksum?: string | null;
  delete_at?: string | null;
  faces_detected?: number | null;
  uploaded_by: string;
  uploaded_at: string;
}

/** Erreur RFC 7807 renvoyée par tous les services */
export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string;
  instance?: string;
  trace_id?: string;
}
