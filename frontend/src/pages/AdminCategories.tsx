import { refreshManagement } from "../api/management";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { Category, Course, Page } from "../api/types";
import { Failure, PageControls } from "../components/Management";
import { Message } from "../components/ui";

type Kind = "colleges" | "courses" | "types";
type Item = Category | Course;

export default function AdminCategories() {
  const [kind, setKind] = useState<Kind>("colleges");
  return (
    <section className="standard-page">
      <h1>分类与课程</h1>
      <label className="form-field">
        分类类别
        <select
          aria-label="分类类别"
          className="field"
          value={kind}
          onChange={(event) => setKind(event.target.value as Kind)}
        >
          <option value="colleges">学院</option>
          <option value="courses">课程</option>
          <option value="types">资料类型</option>
        </select>
      </label>
      <CategoryManager key={kind} kind={kind} />
    </section>
  );
}

function CategoryManager({ kind }: { kind: Kind }) {
  const client = useQueryClient();
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [editing, setEditing] = useState<Item>();
  const query = new URLSearchParams({
    page: String(page),
    page_size: "20",
    keyword,
  }).toString();
  const colleges = useQuery({
    queryKey: ["admin", "all-colleges"],
    enabled: kind === "courses",
    queryFn: async ({ signal }) => {
      const items: Category[] = [];
      for (let page = 1; ; page++) {
        const result = await api.adminColleges(
          `page=${page}&page_size=100`,
          signal,
        );
        items.push(...result.items);
        if (items.length >= result.total || !result.items.length) return items;
      }
    },
  });
  const result = useQuery<Page<Item>>({
    queryKey: ["admin", "categories", kind, query],
    queryFn: ({ signal }) =>
      kind === "courses"
        ? api.adminCourses(query, signal)
        : kind === "colleges"
          ? api.adminColleges(query, signal)
          : api.adminTypes(query, signal),
  });
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const name = String(form.get("name") || "").trim();
      if (kind === "courses") {
        const body = {
          name,
          college_ids: form.getAll("college_ids").map(String),
          aliases: String(form.get("aliases") || "")
            .split(/[，,\n]/)
            .map((item) => item.trim())
            .filter(Boolean),
        };
        return editing
          ? api.editCourse(editing.id, body)
          : api.createCourse(body);
      }
      return kind === "colleges"
        ? editing
          ? api.editCollege(editing.id, { name })
          : api.createCollege({ name })
        : editing
          ? api.editType(editing.id, { name })
          : api.createType({ name });
    },
    onSuccess: async () => {
      setEditing(undefined);
      setRevision((value) => value + 1);
      await refreshManagement(client);
    },
  });
  const toggle = useMutation({
    mutationFn: (item: Item) =>
      kind === "courses"
        ? api.editCourse(item.id, { active: !item.active })
        : kind === "colleges"
          ? api.editCollege(item.id, { active: !item.active })
          : api.editType(item.id, { active: !item.active }),
    onSuccess: async () => {
      await refreshManagement(client);
    },
  });
  const collegeOptions = colleges.data ?? [];
  const currentIds =
    editing && "college_ids" in editing ? editing.college_ids : [];
  return (
    <>
      {kind !== "courses" || colleges.data ? (
        <form
          className="panel management-actions"
          key={editing?.id ?? `create-${revision}`}
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(new FormData(event.currentTarget));
          }}
        >
          <fieldset disabled={save.isPending} className="management-fieldset">
            <legend>{editing ? "编辑分类" : "新增分类"}</legend>
            <label className="form-field">
              名称
              <input
                className="field"
                name="name"
                required
                maxLength={100}
                defaultValue={editing?.name ?? ""}
              />
            </label>
            {kind === "courses" && (
              <>
                <label className="form-field">
                  所属学院
                  <select
                    aria-label="所属学院"
                    className="field"
                    name="college_ids"
                    multiple
                    required
                    defaultValue={currentIds}
                  >
                    {collegeOptions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                        {!item.active && "（已停用）"}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="form-field">
                  课程别名
                  <textarea
                    className="field"
                    aria-label="课程别名"
                    name="aliases"
                    placeholder="使用逗号或换行分隔"
                    defaultValue={
                      editing && "aliases" in editing
                        ? editing.aliases.join("\n")
                        : ""
                    }
                  />
                </label>
              </>
            )}
            <div className="management-buttons">
              <button className="button primary">
                {editing ? "保存分类" : "新增分类"}
              </button>
              {editing && (
                <button
                  type="button"
                  className="button"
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
      ) : (
        <Message
          title={colleges.isError ? colleges.error.message : "正在加载学院…"}
          action={
            colleges.isError ? (
              <button
                className="button"
                onClick={() => void colleges.refetch()}
              >
                重试
              </button>
            ) : undefined
          }
        />
      )}
      <form
        className="management-filters"
        onSubmit={(event) => {
          event.preventDefault();
          setKeyword(
            String(new FormData(event.currentTarget).get("keyword") || ""),
          );
          setPage(1);
        }}
      >
        <label>
          检索分类
          <input className="field" name="keyword" />
        </label>
        <button className="button">检索</button>
      </form>
      <Failure error={toggle.error} />
      {result.isPending && <Message title="正在加载分类…" busy />}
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
          <div className="management-table-scroll">
            <table className="management-table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {result.data.items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      {item.name}
                      {"aliases" in item && (
                        <p className="muted">{item.aliases.join("、")}</p>
                      )}
                    </td>
                    <td>{item.active ? "已启用" : "已停用"}</td>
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
                        <button
                          className="button"
                          disabled={toggle.isPending}
                          onClick={() => toggle.mutate(item)}
                        >
                          {item.active ? "停用" : "启用"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PageControls
            page={page}
            total={result.data.total}
            onPage={setPage}
          />
        </>
      )}
    </>
  );
}
