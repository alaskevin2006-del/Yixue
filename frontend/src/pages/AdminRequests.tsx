import {
  refreshManagement,
  requestLabels,
  classificationValues,
} from "../api/management";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { catalogQuery } from "../api/queries";
import { api } from "../api/client";
import type { RequestItem, RequestStatus } from "../api/types";
import ClassificationFields from "../components/ClassificationFields";
import { Failure, PageControls } from "../components/Management";
import { Message } from "../components/ui";

export default function AdminRequests() {
  const client = useQueryClient();
  const catalog = useQuery(catalogQuery);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<RequestItem>();
  const params = new URLSearchParams({
    page: String(page),
    page_size: "20",
    keyword,
  });
  if (status) params.set("status", status);
  const result = useQuery({
    queryKey: ["admin", "requests", params.toString()],
    queryFn: ({ signal }) => api.adminRequests(params.toString(), signal),
  });
  const save = useMutation({
    mutationFn: (form: FormData) => {
      if (!form.has("classification_ready"))
        throw new Error("分类尚未加载，请重试后保存");
      const body = {
        title: String(form.get("title") || "").trim(),
        description: String(form.get("description") || "").trim(),
        ...classificationValues(form),
      };
      return editing
        ? api.editRequest(editing.id, {
            ...body,
            status: String(form.get("status")) as RequestStatus,
          })
        : api.createRequest(body);
    },
    onSuccess: async () => {
      setEditing(undefined);
      setRevision((value) => value + 1);
      await refreshManagement(client);
    },
  });
  return (
    <section className="standard-page">
      <h1>征集管理</h1>
      <form
        className="panel management-actions"
        key={editing?.id ?? `create-${revision}`}
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <fieldset disabled={save.isPending} className="management-fieldset">
          <legend>{editing ? "编辑征集" : "新建征集"}</legend>
          <label className="form-field">
            征集标题
            <input
              className="field"
              name="title"
              required
              maxLength={200}
              defaultValue={editing?.title ?? ""}
            />
          </label>
          <label className="form-field">
            征集说明
            <textarea
              className="field"
              aria-label="征集说明"
              name="description"
              required
              maxLength={10000}
              defaultValue={editing?.description ?? ""}
            />
          </label>
          <ClassificationFields initial={editing} />
          {editing && (
            <label className="form-field">
              征集状态
              <select
                aria-label="征集状态"
                className="field"
                name="status"
                defaultValue={editing.status}
              >
                <option value="open">征集中</option>
                <option value="completed">已完成</option>
                <option value="closed">已关闭</option>
              </select>
            </label>
          )}
          <div className="management-buttons">
            <button className="button primary" disabled={!catalog.data}>
              {editing ? "保存征集" : "发布征集"}
            </button>
            {editing && (
              <button
                className="button"
                type="button"
                onClick={() => {
                  setEditing(undefined);
                  save.reset();
                }}
              >
                取消编辑
              </button>
            )}
          </div>
        </fieldset>
        <Failure error={save.error} />
      </form>
      <form
        className="management-filters"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          setKeyword(String(form.get("keyword") || ""));
          setStatus(String(form.get("status") || ""));
          setPage(1);
        }}
      >
        <label>
          检索征集
          <input className="field" name="keyword" />
        </label>
        <label>
          筛选状态
          <select aria-label="筛选状态" className="field" name="status">
            <option value="">全部</option>
            <option value="open">征集中</option>
            <option value="completed">已完成</option>
            <option value="closed">已关闭</option>
          </select>
        </label>
        <button className="button">检索</button>
      </form>
      {result.isPending && <Message title="正在加载征集…" busy />}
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
            <table className="management-table">
              <thead>
                <tr>
                  <th>征集</th>
                  <th>状态</th>
                  <th>响应</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {result.data.items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      {item.title}
                      <p className="muted">{item.description}</p>
                    </td>
                    <td>{requestLabels[item.status]}</td>
                    <td>{item.submission_count}</td>
                    <td>
                      <div className="management-buttons">
                        <button
                          className="button"
                          onClick={() => {
                            setEditing(item);
                            save.reset();
                          }}
                        >
                          编辑
                        </button>
                        <Link
                          className="button"
                          to={`/admin/resources?request_id=${encodeURIComponent(item.id)}`}
                        >
                          关联投稿
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!result.data.total && <Message title="暂无征集" />}
          <PageControls
            page={page}
            total={result.data.total}
            onPage={setPage}
          />
        </>
      )}
    </section>
  );
}
