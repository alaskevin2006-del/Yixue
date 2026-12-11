import { refreshManagement, classificationValues } from "../api/management";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { catalogQuery } from "../api/queries";
import { uploadAttachment } from "../api/upload";
import { formatFileSize } from "../api/resourcePresentation";
import ClassificationFields from "../components/ClassificationFields";

import { Message } from "../components/ui";

type Row = {
  id: string;
  file: File;
  title: string;
  year: string;
  typeId: string;
  status: "pending" | "working" | "success" | "failed";
  progress: number;
  error?: string;
  fileId?: string;
  resourceId?: string;
};

export default function AdminImport() {
  const client = useQueryClient();
  const catalog = useQuery(catalogQuery);
  const config = useQuery({
    queryKey: ["uploads-config"],
    queryFn: ({ signal }) => api.uploadConfig(signal),
  });
  const [rows, setRows] = useState<Row[]>([]);
  const [running, setRunning] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [notice, setNotice] = useState("");
  const form = useRef<HTMLFormElement>(null);
  const active = useRef<AbortController | null>(null);
  const keys = useRef(new Map<string, { fingerprint: string; key: string }>());
  useEffect(
    () => () => {
      active.current?.abort();
    },
    [],
  );
  function add(files: File[]) {
    if (!config.data) return;
    const allowed = config.data.allowed_extensions.map((item) =>
      item.replace(/^\./, "").toLowerCase(),
    );
    const accepted: Row[] = [];
    const rejected: string[] = [];
    for (const file of files) {
      if (
        !file.size ||
        file.size > config.data.max_file_size_bytes ||
        !allowed.includes(file.name.split(".").pop()?.toLowerCase() ?? "")
      )
        rejected.push(`${file.name} 大小或格式不符合要求`);
      else if (rows.length + accepted.length >= 100)
        rejected.push("单次最多录入100份资料");
      else
        accepted.push({
          id: crypto.randomUUID(),
          file,
          title: file.name.replace(/\.[^.]+$/, ""),
          year: "",
          typeId: "",
          status: "pending",
          progress: 0,
        });
    }
    setRows((items) => [...items, ...accepted]);
    setNotice(rejected.join("。"));
  }
  async function commit(data: FormData, only?: string) {
    if (running) return;
    const classification = classificationValues(data);
    if (
      !classification.college_ids.length ||
      !classification.course_id ||
      !classification.type_id ||
      !data.has("confirmed")
    ) {
      setNotice("请选择学院、课程、类型并确认分享权限。");
      return;
    }
    const selected = rows.filter(
      (row) => row.status !== "success" && (!only || row.id === only),
    );
    if (!selected.length) return;
    if (selected.some((row) => !row.title.trim())) {
      setNotice("每份资料都需要标题。");
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setRunning(true);
    setNotice("");
    const update = (id: string, patch: Partial<Row>) =>
      setRows((items) =>
        items.map((item) => (item.id === id ? { ...item, ...patch } : item)),
      );
    try {
      for (const row of selected) {
        if (controller.signal.aborted) break;
        update(row.id, { status: "working", error: undefined });
        try {
          let fileId = row.fileId;
          if (!fileId) {
            const uploaded = await uploadAttachment(
              row.file,
              controller.signal,
              (progress) => update(row.id, { progress }),
              () => update(row.id, { progress: 100 }),
            );
            fileId = uploaded.fileId;
            update(row.id, { fileId });
          }
          if (controller.signal.aborted) break;
          const body = {
            ...classification,
            course_id: classification.course_id,
            type_id: row.typeId || classification.type_id,
            year: row.year ? Number(row.year) : classification.year,
            title: row.title.trim(),
            source: String(data.get("source") || "").trim() || null,
            version: String(data.get("version") || "").trim() || null,
            description: String(data.get("description") || "").trim() || null,
            file_ids: [fileId],
            request_id: null,
            share_confirmed: true as const,
          };
          const fingerprint = JSON.stringify(body);
          let key = keys.current.get(row.id);
          if (key?.fingerprint !== fingerprint) {
            key = { fingerprint, key: crypto.randomUUID() };
            keys.current.set(row.id, key);
          }
          const resource = await api.createAdminResource(body, key.key);
          update(row.id, { status: "success", resourceId: resource.id });
        } catch (error) {
          if (!controller.signal.aborted)
            update(row.id, {
              status: "failed",
              error:
                error instanceof Error ? error.message : "录入失败，请重试",
            });
        }
      }
      await refreshManagement(client);
    } finally {
      active.current = null;
      setRunning(false);
    }
  }
  if (config.isError)
    return (
      <Message
        title={config.error.message}
        action={
          <button className="button" onClick={() => void config.refetch()}>
            重试
          </button>
        }
      />
    );
  if (!config.data) return <Message title="正在加载录入配置…" busy />;
  return (
    <section className="standard-page">
      <h1>批量录入</h1>
      <p className="muted">
        每个文件录入为一份独立资料，共用下列分类；成功条目不会重复提交。
      </p>
      <form
        ref={form}
        className="panel management-actions"
        onSubmit={(event) => {
          event.preventDefault();
          void commit(new FormData(event.currentTarget));
        }}
      >
        <fieldset className="management-fieldset" disabled={running}>
          <legend>公共编目信息</legend>
          <ClassificationFields required />
          <div className="form-grid">
            <label className="form-field">
              来源
              <input className="field" name="source" />
            </label>
            <label className="form-field">
              版本
              <input className="field" name="version" />
            </label>
            <label className="form-field full-field">
              资料说明
              <textarea className="field" name="description" />
            </label>
          </div>
          <div className="import-upload-section">
            <div className="section-header">
              <span className="import-upload-label">录入附件</span>
              <span className="archive-mono muted">{rows.length} / 100</span>
            </div>
            <p className="attachment-limits muted">
              {config.data.allowed_extensions.join("、").toUpperCase()} · 单个文件最大{" "}
              {formatFileSize(config.data.max_file_size_bytes)}，每份资料一个附件。
            </p>
            <label
              className={dragging ? "drop-area drop-area-active" : "drop-area"}
              onDragEnter={(event) => {
                event.preventDefault();
                if (!running) setDragging(true);
              }}
              onDragOver={(event) => {
                event.preventDefault();
                if (!running && !dragging) setDragging(true);
              }}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                  setDragging(false);
                }
              }}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                if (!running) add(Array.from(event.dataTransfer.files));
              }}
            >
              <Upload size={22} aria-hidden="true" />
              <span>
                {dragging ? "松开鼠标即可添加到录入队列" : "拖放多个文件到这里，或点击选择"}
              </span>
              <input
                type="file"
                className="sr-only"
                multiple
                aria-label="选择录入附件"
                accept={config.data.allowed_extensions
                  .map((item) => "." + item.replace(/^\./, ""))
                  .join(",")}
                onChange={(event) => {
                  add(Array.from(event.target.files ?? []));
                  event.target.value = "";
                }}
              />
            </label>
          </div>
          {rows.length > 0 && (
            <ul className="upload-queue">
            {rows.map((row) => (
              <li key={row.id}>
                <div className="file-info">
                  <label className="form-field">
                    资料标题
                    <input
                      className="field"
                      aria-label={`标题 ${row.file.name}`}
                      value={row.title}
                      maxLength={200}
                      required
                      disabled={row.status === "success"}
                      onChange={(event) =>
                        setRows((items) =>
                          items.map((item) =>
                            item.id === row.id
                              ? { ...item, title: event.target.value }
                              : item,
                          ),
                        )
                      }
                    />
                  </label>
                  <div className="form-grid">
                    <label className="form-field">
                      年份
                      <input
                        className="field"
                        type="number"
                        min={1900}
                        max={2200}
                        aria-label={`年份 ${row.file.name}`}
                        placeholder="沿用公共年份"
                        value={row.year}
                        disabled={row.status === "success"}
                        onChange={(event) =>
                          setRows((items) =>
                            items.map((item) =>
                              item.id === row.id
                                ? { ...item, year: event.target.value }
                                : item,
                            ),
                          )
                        }
                      />
                    </label>
                    <label className="form-field">
                      资料类型
                      <select
                        className="field"
                        aria-label={`类型 ${row.file.name}`}
                        value={row.typeId}
                        disabled={row.status === "success"}
                        onChange={(event) =>
                          setRows((items) =>
                            items.map((item) =>
                              item.id === row.id
                                ? { ...item, typeId: event.target.value }
                                : item,
                            ),
                          )
                        }
                      >
                        <option value="">沿用公共类型</option>
                        {(catalog.data?.resource_types ?? []).map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <span>{row.file.name}</span>
                  <span>
                    {row.status === "success"
                      ? "录入成功"
                      : row.status === "working"
                        ? `正在录入 ${row.progress}%`
                        : row.status === "failed"
                          ? "录入失败"
                          : "等待录入"}
                  </span>
                  {row.error && (
                    <p role="alert" className="error-text">
                      {row.error}
                    </p>
                  )}
                </div>
                <div className="management-buttons">
                  {row.resourceId ? (
                    <Link
                      className="button"
                      to={`/admin/resources/${encodeURIComponent(row.resourceId)}`}
                    >
                      查看资料
                    </Link>
                  ) : (
                    <>
                      <button
                        className="button"
                        type="button"
                        onClick={() =>
                          setRows((items) =>
                            items.filter((item) => item.id !== row.id),
                          )
                        }
                      >
                        移除
                      </button>
                      {row.status === "failed" && (
                        <button
                          type="button"
                          className="button"
                          onClick={() => {
                            if (form.current?.reportValidity())
                              void commit(new FormData(form.current), row.id);
                          }}
                        >
                          重试此项
                        </button>
                      )}
                    </>
                  )}
                </div>
              </li>
            ))}
            </ul>
          )}
          <label className="confirm-sharing">
            <input type="checkbox" name="confirmed" required />
            我确认有权分享这些资料
          </label>
          <button
            className="button primary"
            disabled={!rows.some((row) => row.status !== "success") || running}
          >
            {running ? "正在录入…" : "开始录入"}
          </button>
        </fieldset>
        {notice && (
          <p role="alert" className="error-text">
            {notice}
          </p>
        )}
      </form>
    </section>
  );
}
