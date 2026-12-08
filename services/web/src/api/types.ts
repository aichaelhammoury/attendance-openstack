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
  counts?: Counts;
  created_at: string;
}

/** attendance-service : Counts */
export interface Counts {
  on_official_list?: number;
  present?: number;
  absent?: number;
  /** Reconnus mais absents de la liste officielle */
  flagged?: number;
  /** Visages détectés sans correspondance au-dessus du seuil */
  unknown_faces?: number;
}

export type AttendanceStatus = 'P' | 'A';

/** attendance-service : AttendanceRecord (une ligne par étudiant de la liste officielle) */
export interface AttendanceRecord {
  student_id: string;
  cne: string;
  first_name: string;
  last_name: string;
  status: AttendanceStatus;
  source: 'FACE' | 'MANUAL';
  /** Score de similarité SFace (cosinus, -1 à 1) ; null si l'étudiant n'a pas été reconnu */
  confidence?: number | null;
  /** ID Keystone de l'enseignant qui a corrigé */
  corrected_by?: string | null;
  correction_reason?: string | null;
  updated_at?: string;
}

/** Reconnu parmi les inscrits du module mais absent de la liste officielle */
export interface FlaggedStudent {
  student_id?: string;
  cne?: string;
  first_name?: string;
  last_name?: string;
  confidence?: number;
}

/** attendance-service : AttendanceSheet (GET /sessions/{id}/attendance) */
export interface AttendanceSheet {
  session_id: string;
  counts: Counts;
  records: AttendanceRecord[];
  flagged: FlaggedStudent[];
}

/** attendance-service : AttendanceCorrection (corps du PATCH) */
export interface AttendanceCorrection {
  status: AttendanceStatus;
  /** 3 à 200 caractères */
  reason: string;
}

/** attendance-service : réponse de POST /sessions/{id}/close (T32) */
export interface SessionCloseResult {
  session_id: string;
  status: Exclude<SessionStatus, 'OPEN'>;
}

export type ExportFormat = 'csv' | 'xlsx' | 'pdf';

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
