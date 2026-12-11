import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { catalogQuery } from "../api/queries";
import type { RequestItem, ResourceDetail } from "../api/types";
import { Message } from "./ui";

export default function ClassificationFields({
  initial,
  required = false,
}: {
  initial?: ResourceDetail | RequestItem;
  required?: boolean;
}) {
  const catalog = useQuery(catalogQuery);
  const [colleges, setColleges] = useState(
    initial?.colleges.map((item) => item.id) ?? [],
  );
  const [keyword, setKeyword] = useState("");
  const query = new URLSearchParams({ page_size: "100", keyword });
  for (const id of colleges) query.append("college_ids", id);
  const courses = useQuery({
    queryKey: ["courses", query.toString()],
    queryFn: ({ signal }) => api.courses(query.toString(), signal),
  });
  if (catalog.isError && !catalog.data)
    return (
      <Message
        title={catalog.error.message}
        action={
          <button
            type="button"
            className="button"
            onClick={() => void catalog.refetch()}
          >
            重试分类
          </button>
        }
      />
    );
  if (!catalog.data) return <Message title="正在加载分类…" busy />;
  const collegeOptions = [
    ...catalog.data.colleges,
    ...(initial?.colleges.filter(
      (item) => !catalog.data.colleges.some((choice) => choice.id === item.id),
    ) ?? []),
  ];
  const typeOptions = [
    ...catalog.data.resource_types,
    ...(initial?.resource_type &&
    !catalog.data.resource_types.some(
      (item) => item.id === initial.resource_type?.id,
    )
      ? [initial.resource_type]
      : []),
  ];
  const courseOptions = [...(courses.data?.items ?? [])];
  if (
    initial?.course &&
    !courseOptions.some((item) => item.id === initial.course?.id)
  )
    courseOptions.unshift(initial.course);
  const activeCollegeIds = collegeOptions
    .filter((item) => item.active)
    .map((item) => item.id);
  const allActiveSelected =
    activeCollegeIds.length > 0 &&
    activeCollegeIds.every((id) => colleges.includes(id));

  function toggleCollege(id: string) {
    setColleges((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  }

  return (
    <div className="form-grid classification-fields">
      <input type="hidden" name="classification_ready" value="true" />
      <div
        className="check-group full-field college-check-group"
        role="group"
        aria-labelledby="classification-colleges-label"
      >
        <div className="college-check-header">
          <span
            id="classification-colleges-label"
            className="college-check-title"
          >
            适用学院{required ? "（至少选一项，可多选）" : "（可多选）"}
          </span>
          {activeCollegeIds.length > 1 && (
            <button
              type="button"
              className="text-link college-select-all"
              onClick={() =>
                setColleges(allActiveSelected ? [] : activeCollegeIds)
              }
            >
              {allActiveSelected ? "清空" : "全选"}
            </button>
          )}
        </div>
        <div className="college-check-options">
          {collegeOptions.map((item) => (
            <label key={item.id}>
              <input
                type="checkbox"
                name="college_ids"
                value={item.id}
                checked={colleges.includes(item.id)}
                onChange={() => toggleCollege(item.id)}
              />
              <span>
                {item.name}
                {!item.active && "（已停用）"}
              </span>
            </label>
          ))}
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="classification-course">课程</label>
        <select
          id="classification-course"
          aria-label="课程"
          name="course_id"
          className="field"
          required={required}
          defaultValue={initial?.course?.id ?? ""}
        >
          <option value="">{required ? "选择课程" : "不限定"}</option>
          {courseOptions.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <details className="submission-course-search">
          <summary>检索课程</summary>
          <input
            className="field"
            type="search"
            aria-label="查找课程"
            placeholder="输入课程关键词"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
        </details>
        {courses.isError && (
          <button
            type="button"
            className="text-link"
            onClick={() => void courses.refetch()}
          >
            课程加载失败，重试
          </button>
        )}
      </div>
      <label className="form-field">
        资料类型
        <select
          aria-label="资料类型"
          name="type_id"
          className="field"
          required={required}
          defaultValue={initial?.resource_type?.id ?? ""}
        >
          <option value="">{required ? "选择资料类型" : "不限定"}</option>
          {typeOptions.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
              {!item.active && "（已停用）"}
            </option>
          ))}
        </select>
      </label>
      <fieldset className="check-group">
        <legend>适用年级</legend>
        {catalog.data.grades.map((item) => (
          <label key={item.value}>
            <input
              type="checkbox"
              name="grades"
              value={item.value}
              defaultChecked={initial?.grades.includes(item.value)}
            />
            {item.label}
          </label>
        ))}
      </fieldset>
      <label className="form-field">
        学期
        <select
          aria-label="学期"
          className="field"
          name="semester"
          defaultValue={initial?.semester ?? ""}
        >
          <option value="">不限定</option>
          {catalog.data.semesters.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <label className="form-field">
        归档年份
        <input
          className="field"
          name="year"
          type="number"
          min={1900}
          max={2200}
          defaultValue={initial?.year ?? ""}
        />
      </label>
    </div>
  );
}
