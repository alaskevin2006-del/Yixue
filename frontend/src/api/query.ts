import {
  GetResourcesSort,
  GetResourcesStatus,
  GetResourcesReviewStatus,
  GetResourcesSafetyStatus,
  GetResourcesVisibility,
  GetResourcesGradesItem,
  GetResourcesSemestersItem,
  type GetResourcesParams,
} from "./generated/api";
import { ApiError } from "./transport";

function choice<T extends string | number>(
  value: unknown,
  values: readonly T[],
): T {
  const match = values.find((item) => item === value);
  if (match === undefined)
    throw new ApiError(422, "筛选参数不正确", "VALIDATION_ERROR");
  return match;
}
function number(value: string): number {
  const parsed = Number(value);
  if (!value.trim() || !Number.isSafeInteger(parsed))
    throw new ApiError(422, "分页或年份参数不正确", "VALIDATION_ERROR");
  return parsed;
}

/** URL/UI state -> generated params. Orval serializes arrays as repeated keys. */
export function listParams(search: string): GetResourcesParams {
  const query = new URLSearchParams(search);
  const result: GetResourcesParams = {};
  for (const key of ["keyword", "request_id"] as const)
    if (query.has(key)) result[key] = query.get(key)!;
  for (const key of ["college_ids", "course_ids", "type_ids"] as const)
    if (query.has(key)) result[key] = query.getAll(key);
  for (const key of ["page", "page_size"] as const)
    if (query.has(key)) result[key] = number(query.get(key)!);
  if (query.has("years")) result.years = query.getAll("years").map(number);
  if (query.has("grades"))
    result.grades = query
      .getAll("grades")
      .map((value) =>
        choice(number(value), Object.values(GetResourcesGradesItem)),
      );
  if (query.has("semesters"))
    result.semesters = query
      .getAll("semesters")
      .map((value) => choice(value, Object.values(GetResourcesSemestersItem)));
  if (query.has("sort"))
    result.sort = choice(query.get("sort"), Object.values(GetResourcesSort));
  if (query.has("status"))
    result.status = choice(
      query.get("status"),
      Object.values(GetResourcesStatus),
    );
  if (query.has("review_status"))
    result.review_status = choice(
      query.get("review_status"),
      Object.values(GetResourcesReviewStatus),
    );
  if (query.has("safety_status"))
    result.safety_status = choice(
      query.get("safety_status"),
      Object.values(GetResourcesSafetyStatus),
    );
  if (query.has("visibility"))
    result.visibility = choice(
      query.get("visibility"),
      Object.values(GetResourcesVisibility),
    );
  return result;
}
