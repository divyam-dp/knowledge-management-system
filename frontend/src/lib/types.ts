export type Role = "OWNER" | "ADMIN" | "MEMBER" | "VIEWER";
export type Status = "Indexed" | "Processing" | "Ready";
export interface Item {
  id: string;
  name: string;
  kind: "folder" | "file";
  parent: string | null;
  scope: "mine" | "shared";
  ext?: string;
  size?: string;
  owner: string;
  modified: string;
  status?: Status;
  deleted?: { by: string; at: string };
}
export interface Member { id: string; name: string; email: string; role: Role; joined: string }
export interface Activity { id: string; day: string; cat: "Documents" | "Folders" | "Organization" | "Members"; text: string; time: string }
