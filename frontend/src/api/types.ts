/** Wire types come exclusively from OpenAPI/Orval. These aliases keep UI imports stable. */
import type * as Contract from "./generated/api";
export type {
  Authenticated,
  VerifyResult,
  RegistrationInfo,
  User,
  Catalog,
  Category,
  Course,
  Dashboard,
  FileAccess,
  UploadConfig,
  UploadInit,
  UploadPlan,
  UploadState,
} from "./generated/api";
export type EmailChallenge = Contract.Challenge;
export type Role = Contract.User["role"];
export type Grade = Contract.Resource["grades"][number];
export type Semester = NonNullable<Contract.Resource["semester"]>;
export type Sort = NonNullable<Contract.GetResourcesParams["sort"]>;
export type RequestStatus = Contract.RequestItem["status"];
export type Page<T> = Omit<Contract.ResourcePageResponse["data"], "items"> & {
  items: T[];
};
// Optional presentation metadata used by the demo. The real API may omit it.
export type Attachment = Contract.Attachment & { download_supported?: boolean };
export type ResourceDetail = Omit<Contract.Resource, "files"> & {
  archive_code?: string;
  files: Attachment[];
};
export type ResourceSummary = ResourceDetail;
export type RequestItem = Contract.RequestItem & { archive_code?: string };
// The submission form always supplies all editable fields, including explicit nulls.
export type CreateResource = Required<Contract.ResourceFields>;
