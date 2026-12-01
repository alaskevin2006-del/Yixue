import type { QueryClient } from "@tanstack/react-query";
import type { Grade, Semester } from "./types";
export const visibilityLabels = {
  published: "已公开",
  hidden: "已隐藏",
  withdrawn: "已撤回",
} as const;
export const requestLabels = {
  open: "征集中",
  completed: "已完成",
  closed: "已关闭",
} as const;

export async function refreshManagement(client: QueryClient) {
  await Promise.all(
    [
      "resources",
      "resource",
      "my-resources",
      "my-resource",
      "admin",
      "requests",
      "request",
      "catalog",
      "courses",
      "course",
    ].map((key) => client.invalidateQueries({ queryKey: [key] })),
  );
}

export function classificationValues(data: FormData) {
  return {
    college_ids: data.getAll("college_ids").map(String),
    course_id: String(data.get("course_id") || "") || null,
    type_id: String(data.get("type_id") || "") || null,
    grades: data.getAll("grades").map((value) => Number(value) as Grade),
    semester: (String(data.get("semester") || "") || null) as Semester | null,
    year: data.get("year") ? Number(data.get("year")) : null,
  };
}
