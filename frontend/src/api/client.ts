import * as contract from "./generated/api";
import { ApiError, unwrap } from "./transport";
import { listParams } from "./query";
import type {
  CreateResource,
  Page,
  ResourceDetail,
  RequestItem,
  UploadInit,
} from "./types";
export { ApiError, setUnauthorizedHandler } from "./transport";

export const mockEnabled =
  import.meta.env.DEV && import.meta.env.VITE_ENABLE_MOCKS !== "false";

/** Thin UI adapter: generated functions own every JSON endpoint/body/response. */
export const api = {
  async session(signal?: AbortSignal) {
    try {
      return await unwrap(contract.getAuthMe({ signal }));
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  },
  logout: () => unwrap(contract.postAuthLogout()),
  authMethods: (signal?: AbortSignal) =>
    mockEnabled
      ? Promise.resolve({ email: true, password: false })
      : unwrap(contract.getAuthMethods({ signal })),
  passwordLogin: (email: string, password: string, returnTo: string) =>
    unwrap(contract.postAuthPassword({ email, password, return_to: returnTo })),
  changePassword: (current: string, next: string) =>
    unwrap(
      contract.postAuthChangePassword({
        current_password: current,
        new_password: next,
      }),
    ),
  accounts: (page: number, keyword: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminAccounts({ page, keyword }, { signal })),
  createAccounts: (body: contract.AccountBatch) =>
    unwrap(contract.postAdminAccounts(body)),
  setAccountActive: (id: string, active: boolean) =>
    unwrap(contract.patchAdminAccountsById(encodeURIComponent(id), { active })),
  resetAccountPassword: (id: string) =>
    unwrap(contract.postAdminAccountsByIdResetPassword(encodeURIComponent(id))),
  startEmailLogin: (email: string, returnTo: string) =>
    unwrap(contract.postAuthStart({ email, return_to: returnTo })),
  verifyEmail: (challengeId: string, code: string) =>
    unwrap(contract.postAuthVerify({ challenge_id: challengeId, code })),
  registration: (signal?: AbortSignal) =>
    unwrap(contract.getAuthRegistration({ signal })),
  register: (displayName: string) =>
    unwrap(contract.postAuthRegister({ display_name: displayName })),
  catalog: (signal?: AbortSignal) => unwrap(contract.getCatalog({ signal })),
  courses: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getCourses(listParams(params), { signal })),
  course: (id: string, signal?: AbortSignal) =>
    unwrap(contract.getCoursesById(encodeURIComponent(id), { signal })),
  resources: (
    params: string,
    signal?: AbortSignal,
  ): Promise<Page<ResourceDetail>> =>
    unwrap(contract.getResources(listParams(params), { signal })),
  resource: (id: string, signal?: AbortSignal): Promise<ResourceDetail> =>
    unwrap(contract.getResourcesById(encodeURIComponent(id), { signal })),
  requests: (
    params: string,
    signal?: AbortSignal,
  ): Promise<Page<RequestItem>> =>
    unwrap(contract.getRequests(listParams(params), { signal })),
  requestDetails: (id: string, signal?: AbortSignal): Promise<RequestItem> =>
    unwrap(contract.getRequestsById(encodeURIComponent(id), { signal })),
  uploadConfig: (signal?: AbortSignal) =>
    unwrap(contract.getUploadsConfig({ signal })),
  planUpload: (file: UploadInit) => unwrap(contract.postUploadsPresign(file)),
  finishUpload: (id: string) =>
    unwrap(contract.postUploadsByIdComplete(encodeURIComponent(id))),
  uploadState: (id: string, signal?: AbortSignal) =>
    unwrap(contract.getUploadsById(encodeURIComponent(id), { signal })),
  cancelUpload: (id: string) =>
    unwrap(contract.deleteUploadsById(encodeURIComponent(id))),
  createResource: (
    fields: CreateResource,
    key: string,
  ): Promise<ResourceDetail> =>
    unwrap(
      contract.postResources(fields, { headers: { "Idempotency-Key": key } }),
    ),
  previewFile: (id: string, resourceId: string, signal?: AbortSignal) =>
    unwrap(
      contract.getFilesByIdPreview(
        encodeURIComponent(id),
        { resource_id: resourceId },
        { signal, cache: "no-store" },
      ),
    ),
  downloadFile: (id: string, resourceId: string) =>
    unwrap(
      contract.postFilesByIdDownload(
        encodeURIComponent(id),
        { resource_id: resourceId },
        { cache: "no-store" },
      ),
    ),
  dashboard: (signal?: AbortSignal) =>
    unwrap(contract.getAdminDashboard({ signal })),
  myResources: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getUsersMeResources(listParams(params), { signal })),
  myResource: (id: string, signal?: AbortSignal) =>
    unwrap(
      contract.getUsersMeResourcesById(encodeURIComponent(id), { signal }),
    ),
  editMyResource: (id: string, fields: contract.UpdateResource) =>
    unwrap(contract.patchUsersMeResourcesById(encodeURIComponent(id), fields)),
  withdrawResource: (id: string) =>
    unwrap(contract.postUsersMeResourcesByIdWithdraw(encodeURIComponent(id))),
  adminResources: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminResources(listParams(params), { signal })),
  adminResource: (id: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminResourcesById(encodeURIComponent(id), { signal })),
  editAdminResource: (id: string, fields: contract.UpdateResource) =>
    unwrap(contract.patchAdminResourcesById(encodeURIComponent(id), fields)),
  createAdminResource: (fields: contract.ResourceFields, key: string) =>
    unwrap(
      contract.postAdminResources(fields, {
        headers: { "Idempotency-Key": key },
      }),
    ),
  reviewResource: (id: string, fields: contract.Review) =>
    unwrap(
      contract.postAdminResourcesByIdReview(encodeURIComponent(id), fields),
    ),
  resourceVisibility: (id: string, fields: contract.Visibility) =>
    unwrap(
      contract.patchAdminResourcesByIdVisibility(
        encodeURIComponent(id),
        fields,
      ),
    ),
  batchResources: (fields: contract.Batch) =>
    unwrap(contract.postAdminResourcesBatch(fields)),
  audit: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminAudit(listParams(params), { signal })),
  adminColleges: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminColleges(listParams(params), { signal })),
  adminCourses: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminCourses(listParams(params), { signal })),
  adminTypes: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminResourceTypes(listParams(params), { signal })),
  createCollege: (fields: contract.CategoryInput) =>
    unwrap(contract.postAdminColleges(fields)),
  editCollege: (id: string, fields: contract.UpdateCategory) =>
    unwrap(contract.patchAdminCollegesById(encodeURIComponent(id), fields)),
  createType: (fields: contract.CategoryInput) =>
    unwrap(contract.postAdminResourceTypes(fields)),
  editType: (id: string, fields: contract.UpdateCategory) =>
    unwrap(
      contract.patchAdminResourceTypesById(encodeURIComponent(id), fields),
    ),
  createCourse: (fields: contract.CourseInput) =>
    unwrap(contract.postAdminCourses(fields)),
  editCourse: (id: string, fields: contract.UpdateCourse) =>
    unwrap(contract.patchAdminCoursesById(encodeURIComponent(id), fields)),
  adminRequests: (params: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminRequests(listParams(params), { signal })),
  adminRequest: (id: string, signal?: AbortSignal) =>
    unwrap(contract.getAdminRequestsById(encodeURIComponent(id), { signal })),
  createRequest: (fields: contract.RequestFields) =>
    unwrap(contract.postAdminRequests(fields)),
  editRequest: (id: string, fields: contract.UpdateRequest) =>
    unwrap(contract.patchAdminRequestsById(encodeURIComponent(id), fields)),
};
