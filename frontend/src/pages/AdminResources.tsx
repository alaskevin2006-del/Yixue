import { refreshManagement, classificationValues } from "../api/management";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Batch, BatchAction } from "../api/generated/api";
import { catalogQuery } from "../api/queries";
import { Message } from "../components/ui";
import { Failure, PageControls, ResourceState } from "../components/Management";
import ClassificationFields from "../components/ClassificationFields";

export default function AdminResources() {
  const [params] = useSearchParams();
  return <ResourceManager key={params.toString()} />;
}

function ResourceManager() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const query = new URLSearchParams(params);
  query.set("page", String(page));
  query.set("page_size", "20");
  const results = useQuery({
    queryKey: ["admin", "resources", query.toString()],
    queryFn: ({ signal }) => api.adminResources(query.toString(), signal),
  });
  const catalog = useQuery(catalogQuery);
  const courseQuery = new URLSearchParams({ page_size: "100" });
  if (params.get("college_ids"))
    courseQuery.set("college_ids", params.get("college_ids")!);
  const courses = useQuery({
    queryKey: ["courses", courseQuery.toString()],
    queryFn: ({ signal }) => api.courses(courseQuery.toString(), signal),
  });
  const [selected, setSelected] = useState<string[]>([]);
  const [batchAction, setBatchAction] = useState<BatchAction>("approve");
  const batch = useMutation({
    mutationFn: api.batchResources,
    onSuccess: async (result) => {
      setSelected(result.failures.map((item) => item.id));
      await refreshManagement(client);
    },
  });
  function navigate(next: URLSearchParams) {
    setSelected([]);
    batch.reset();
    setParams(next);
  }
  return (
    <section className="standard-page">
      <h1>资料管理</h1>
      <form
        key={params.toString()}
        className="management-filters"
        onSubmit={(event) => {
          event.preventDefault();
          const next = new URLSearchParams();
          if (params.get("request_id"))
            next.set("request_id", params.get("request_id")!);
          for (const [name, value] of new FormData(event.currentTarget))
            if (value) next.set(name, String(value));
          navigate(next);
        }}
      >
        <label>
          检索管理资料
          <input
            name="keyword"
            className="field"
            defaultValue={params.get("keyword") ?? ""}
          />
        </label>
        <label>
          学院筛选
          <select
            aria-label="学院筛选"
            name="college_ids"
            className="field"
            defaultValue={params.get("college_ids") ?? ""}
          >
            <option value="">全部学院</option>
            {catalog.data?.colleges.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          课程筛选
          <select
            aria-label="课程筛选"
            name="course_ids"
            className="field"
            defaultValue={params.get("course_ids") ?? ""}
          >
            <option value="">全部课程</option>
            {courses.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          审核状态
          <select
            aria-label="审核状态"
            name="review_status"
            className="field"
            defaultValue={params.get("review_status") ?? ""}
          >
            <option value="">全部</option>
            <option value="pending">待审核</option>
            <option value="approved">已审核</option>
            <option value="rejected">未通过审核</option>
          </select>
        </label>
        <label>
          展示状态
          <select
            aria-label="展示状态"
            name="visibility"
            className="field"
            defaultValue={params.get("visibility") ?? ""}
          >
            <option value="">全部</option>
            <option value="published">已公开</option>
            <option value="hidden">已隐藏</option>
            <option value="withdrawn">已撤回</option>
          </select>
        </label>
        <button className="button" type="submit">
          检索
        </button>
        <button
          type="button"
          className="text-link"
          onClick={() => navigate(new URLSearchParams())}
        >
          清除筛选
        </button>
      </form>
      {params.get("request_id") && (
        <p className="muted">正在查看所选征集的关联投稿</p>
      )}
      {results.isPending && <Message title="正在加载资料…" busy />}
      {results.isError && (
        <Message
          title={results.error.message}
          action={
            <button className="button" onClick={() => void results.refetch()}>
              重试
            </button>
          }
        />
      )}
      {results.data && (
        <>
          <div className="panel archive-panel">
            {results.data.items.length > 0 ? (
              <ul className="resource-list admin-resource-list">
                {results.data.items.map((item) => (
                  <li key={item.id} className="resource-row">
                    <input
                      type="checkbox"
                      aria-label={`选择 ${item.title}`}
                      checked={selected.includes(item.id)}
                      disabled={batch.isPending}
                      onChange={(event) =>
                        setSelected((ids) =>
                          event.target.checked
                            ? [...ids, item.id]
                            : ids.filter((id) => id !== item.id),
                        )
                      }
                    />
                    <div className="resource-text">
                      <h2 className="resource-title">
                        <Link
                          to={`/admin/resources/${encodeURIComponent(item.id)}`}
                        >
                          {item.title}
                        </Link>
                      </h2>
                      <ResourceState item={item} />
                      <p className="muted">
                        {item.course.name} ·{" "}
                        {item.colleges.map((college) => college.name).join("、")}
                      </p>
                    </div>
                    {item.can_edit && (
                      <Link
                        className="button"
                        to={`/admin/resources/${encodeURIComponent(item.id)}/edit`}
                      >
                        编辑资料
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <Message title="暂无符合条件的资料" />
            )}
          </div>
          <PageControls
            page={page}
            total={results.data.total}
            onPage={(value) => {
              const next = new URLSearchParams(params);
              next.set("page", String(value));
              navigate(next);
            }}
          />
        </>
      )}
      <form
        className="panel management-actions"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const reason = String(form.get("reason") || "").trim();
          const fields: Batch = {
            resource_ids: selected,
            action: batchAction,
            reason: reason || null,
          };
          if (batchAction === "update_categories") {
            const values = classificationValues(form);
            fields.categories = Object.fromEntries(
              Object.entries(values).filter(([, value]) =>
                Array.isArray(value) ? value.length > 0 : value !== null,
              ),
            );
          }
          batch.mutate(fields);
        }}
      >
        <fieldset disabled={batch.isPending} className="management-fieldset">
          <legend>已选 {selected.length} 条</legend>
          <label className="form-field">
            批量操作
            <select
              aria-label="批量操作"
              className="field"
              value={batchAction}
              onChange={(event) => {
                setBatchAction(event.target.value as BatchAction);
                batch.reset();
              }}
            >
              <option value="approve">通过审核</option>
              <option value="reject">拒绝审核</option>
              <option value="hide">下架</option>
              <option value="publish">上架</option>
              <option value="update_categories">修改分类</option>
            </select>
          </label>
          {batchAction === "update_categories" && (
            <>
              <p className="muted">仅修改选中的分类项，留空项目保持原值。</p>
              <ClassificationFields />
            </>
          )}
          <label className="form-field">
            批量原因
            <input
              className="field"
              name="reason"
              required={batchAction === "reject" || batchAction === "hide"}
              maxLength={2000}
            />
          </label>
          <button
            className="button"
            disabled={!selected.length || batch.isPending}
          >
            执行批量操作
          </button>
        </fieldset>
        <Failure error={batch.error} />
        {batch.data && (
          <div role="status">
            <p>
              成功 {batch.data.success_ids.length} 条，失败{" "}
              {batch.data.failures.length} 条
            </p>
            {batch.data.failures.length > 0 && (
              <ul>
                {batch.data.failures.map((item) => (
                  <li key={item.id}>
                    {results.data?.items.find(
                      (resource) => resource.id === item.id,
                    )?.title ?? item.id}
                    ：{item.message}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </form>
    </section>
  );
}

export function AdminAudit() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const result = useQuery({
    queryKey: ["admin", "audit", page],
    queryFn: ({ signal }) => api.audit(`page=${page}&page_size=20`, signal),
  });
  return (
    <section className="standard-page">
      <h1>操作审计</h1>
      {result.isPending && <Message title="正在加载审计…" busy />}
      {result.isError && (
        <Message
          title={result.error.message}
          action={
            <button className="button" onClick={() => void result.refetch()}>
              重试
            </button>
          }
        />
      )}
      {result.data && (
        <>
          <div className="panel archive-panel management-table-scroll">
            <table className="management-table audit-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作人</th>
                  <th>操作</th>
                  <th>对象</th>
                  <th>原因</th>
                </tr>
              </thead>
              <tbody>
                {result.data.items.map((item) => (
                  <tr key={item.id}>
                    <td>{new Date(item.at).toLocaleString("zh-CN")}</td>
                    <td>{item.actor}</td>
                    <td>{item.action}</td>
                    <td>{item.target}</td>
                    <td>{item.reason ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!result.data.total && <Message title="暂无操作记录" />}
          <PageControls
            page={page}
            total={result.data.total}
            onPage={(value) => setParams({ page: String(value) })}
          />
        </>
      )}
    </section>
  );
}
