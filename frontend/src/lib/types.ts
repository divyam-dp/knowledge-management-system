export type Role = "OWNER" | "ADMIN" | "MEMBER" | "VIEWER";
export type Status = "Indexed" | "Processing" | "Ready" | "Failed";
export interface Item {
  id: string;
  name: string;
  kind: "folder" | "file";
  parent: string | null;
  scope: "mine" | "shared";
  ext?: string;
  size?: string;
  sizeBytes?: number;
  owner: string;
  modified: string;
  modifiedAt?: string;
  status?: Status;
  processingProgress?: number;
  processingStage?: string;
  processingMessage?: string;
  processingError?: string;
  externalShare?: boolean;
  originalOrganizationId?: string;
  originalOrganizationName?: string;
  sharedBy?: string;
  grantedPermission?: "admin" | "member" | "viewer";
  sharedAt?: string;
  accessStatus?: string;
  chunk_count?: number;
  deleted?: { by: string; at: string };
}
export interface Member { id: string; name: string; email: string; role: Role; joined: string }
export interface Activity { id: string; day: string; cat: "Documents" | "Folders" | "Organization" | "Members"; text: string; time: string }

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  organization_id: string | null;
  role: Role | null;
}

export interface AuthSession {
  accessToken: string;
  tokenType: string;
  expiresIn: number;
  onboarding: boolean;
  user: AuthUser;
}

export interface NormalLoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: {
    id: string;
    email: string;
    full_name: string;
    organization_id: string;
    role: Role;
  };
}

export interface OnboardingLoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  onboarding: true;
  user: {
    id: string;
    email: string;
    full_name: string;
    organization_id: null;
    role: null;
  };
}

export type LoginResponse = NormalLoginResponse | OnboardingLoginResponse;

export interface SignupResponse {
  user: {
    id: string;
    email: string;
    full_name: string;
    parent_organization_id: string | null;
    status: string;
    created_at: string;
    updated_at: string;
  };
  membership?: {
    id: string;
    user_id: string;
    organization_id: string;
    employee_id: string | null;
    role: Role;
    status: string;
    joined_at?: string | null;
    created_at?: string;
    updated_at?: string;
  };
}

export interface OrganizationSummary {
  id: string;
  name: string;
}

export interface JoinRequest {
  id: string;
  user_id: string;
  organization_id: string;
  message?: string | null;
  status: "pending" | "approved" | "rejected";
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  created_at?: string;
  updated_at?: string;
  user_email?: string | null;
  user_full_name?: string | null;
  organization_name?: string | null;
}

export interface SharedDocumentDto extends DocumentDto {
  sharing: {
    original_organization_id: string;
    original_organization_name?: string | null;
    shared_by_user_id: string;
    shared_by_name?: string | null;
    shared_by_email?: string | null;
    permission: "admin" | "member" | "viewer";
    shared_at?: string | null;
    access_status: string;
  };
}

export interface SharingActivityDto {
  document_id: string;
  document_name: string;
  document_owner_id?: string | null;
  document_owner_name?: string | null;
  document_owner_email?: string | null;
  original_organization_id: string;
  original_organization_name?: string | null;
  shared_by_user_id: string;
  shared_by_name?: string | null;
  shared_by_email?: string | null;
  recipient_user_id: string;
  recipient_name?: string | null;
  recipient_email?: string | null;
  recipient_organization_id: string;
  recipient_organization_name?: string | null;
  permission: "admin" | "member" | "viewer";
  shared_at?: string | null;
  status: "active" | "revoked" | "unavailable";
  revoked_at?: string | null;
  direction: "outgoing" | "incoming";
  can_revoke: boolean;
}

export interface Membership {
  id: string;
  user_id: string;
  organization_id: string;
  role: Role;
  status: "active" | "inactive" | "removed";
  created_at?: string;
  updated_at?: string;
  joined_at?: string | null;
  left_at?: string | null;
  employee_id?: string | null;
}

/** Backend user record (`serialize_user` in users.py). */
export interface OrganizationUserDto {
  id: string;
  email: string;
  full_name: string;
  parent_organization_id: string;
  status: string;
  created_at?: string;
  updated_at?: string;
}

/** Backend document record (`DocumentResponse`). */
export interface DocumentDto {
  id: string;
  name: string;
  description?: string | null;
  content_type: string;
  size: number;
  folder_id?: string | null;
  created_at: string;
  created_by: string;
  owner_id?: string | null;
  status: string;
  processing_status?: string;
  processing_progress?: number;
  processing_stage?: string;
  processing_message?: string;
  processing_error?: string | null;
  processing_started_at?: string | null;
  processing_completed_at?: string | null;
  deleted_at?: string | null;
  chunk_count?: number;
}

export interface DocumentProcessingStatusDto {
  document_id: string;
  processing_status: string;
  processing_stage?: string | null;
  processing_progress?: number | null;
  processing_error?: string | null;
  processing_job_id?: string | null;
  chunk_count: number;
}

export type UploadQueueStatus =
  | 'selected'
  | 'uploading'
  | 'uploaded'
  | 'failed'
  | 'queued'
  | 'processing'
  | 'extracting'
  | 'chunking'
  | 'embedding'
  | 'indexing'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

export interface UploadQueueEntry {
  clientId: string;
  documentId?: string;
  jobId?: string | null;
  filename: string;
  folderId: string | null;
  folderName?: string;
  status: UploadQueueStatus | string;
  stage?: string | null;
  progress?: number | null;
  error?: string | null;
  attempt?: number;
  maxAttempts?: number;
  createdAt: string;
  updatedAt: string;
  completedAt?: string | null;
  cancelledAt?: string | null;
  source: 'local' | 'server';
  dismissible?: boolean;
}

/** Backend folder record (`FolderResponse`). */
export interface FolderDto {
  id: string;
  name: string;
  parent_folder_id?: string | null;
  created_at: string;
  updated_at: string;
  created_by: string;
  owner_id?: string | null;
  deleted_at?: string | null;
}

export interface PaginatedDocumentsDto {
  items: DocumentDto[];
  pagination: {
    page: number;
    limit: number;
    total: number;
    total_pages: number;
  };
}

export interface FolderListDto {
  items: FolderDto[];
  total: number;
}

export interface AssistantSourceDto {
  source_number: number;
  document_id: string;
  document_name: string;
  chunk_id: string;
  chunk_index?: number | null;
  section_title?: string | null;
  page_number?: number | null;
  score?: number | null;
}

export interface AssistantAskRequest {
  query: string;
  top_k?: number;
}

export interface AssistantAskResponse {
  answer: string;
  sources: AssistantSourceDto[];
}