import { useQuery } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { visibilityLabels } from "../api/management";
import { reviewLabels } from "../api/resourcePresentation";
import { Message, SearchBox } from "../components/ui";
import { PageControls, ResourceFeedback } from "../components/Management";

const visibilityTabs = [
  { value: "", label: "全部" },
  { value: "published", label: "已公开" },
  { value: "hidden", label: "已隐藏" },
  { value: "withdrawn", label: "已撤回" },
] as const;

const submissionDate = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

export default function MySubmissions() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const visibility = params.get("visibility") ?? "";
  const keyword = params.get("keyword") ?? "";
  const query = new URLSearchParams(params);
  query.set("page", String(page));
  query.set("page_size", "20");
  const results = useQuery({
    queryKey: ["my-resources", query.toString()],
    queryFn: ({ signal }) => api.myResources(query.toString(), signal),
  });

  function updateFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (!value) next.delete(key);
    else next.set(key, value);
    if (key !== "page") next.delete("page");
    setParams(next, { preventScrollReset: key !== "page" });
  }

  const hasFilters = Boolean(keyword || visibility);

  return (
    <section className="standard-page submissions-page">
      <Link to="/profile" className="text-link">
        返回个人中心
      </Link>
      <header className="editorial-header my-submissions-header">
        <div>
          <h1>我的投稿</h1>
          <p>查看投稿审核进度、编辑资料信息或管理分享状态。</p>
        </div>
        <SearchBox
          initialValue={keyword}
          label="检索我的投稿"
          placeholder="检索投稿标题或课程…"
          onSearch={(value) => updateFilter("keyword", value)}
        />
      </header>
      <div className="request-toolbar">
        <div className="request-tabs" aria-label="展示状态筛选">
          {visibilityTabs.map((tab) => (
            <button
              key={tab.value || "all"}
              type="button"
              className={
                visibility === tab.value ? "button ink-button" : "button"
              }
              aria-pressed={visibility === tab.value}
              onClick={() => updateFilter("visibility", tab.value)}
            >
              {tab.label}
            </button>
          ))}
        </div>
        {results.data && (
          <span className="archive-results-count">
            共 {results.data.total} 条投稿
          </span>
        )}
      </div>
      <div className="panel archive-panel">
        {results.isPending && <Message title="正在加载投稿…" busy />}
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
        {results.data &&
          (results.data.items.length > 0 ? (
            <ul className="resource-list archive-list">
              {results.data.items.map((item) => {
                const detailPath = `/profile/submissions/${encodeURIComponent(item.id)}`;
                const created = new Date(item.created_at);
                return (
                  <li
                    className="resource-row resource-row-no-code"
                    key={item.id}
                  >
                    <div className="resource-text">
                      <div className="archive-title-line">
                        <h2 className="resource-title">
                          <Link to={detailPath}>{item.title}</Link>
                        </h2>
                        <span
                          className={
                            item.review_status === "approved"
                              ? "type-label request-badge-open"
                              : "type-label"
                          }
                        >
                          {reviewLabels[item.review_status]}
                        </span>
                        <span className="type-label">
                          {visibilityLabels[item.visibility]}
                        </span>
                        {item.safety_status !== "passed" && (
                          <span className="type-label error-text">
                            附件检查未通过
                          </span>
                        )}
                      </div>
                      <ResourceFeedback item={item} />
                      <p className="resource-meta">
                        {[
                          item.course.name,
                          !Number.isNaN(created.getTime()) &&
                            submissionDate.format(created),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    </div>
                    <div className="archive-actions">
                      <Link className="button" to={detailPath}>
                        查看详情
                      </Link>
                      {item.can_edit && (
                        <Link
                          className="button"
                          to={`${detailPath}/edit`}
                        >
                          编辑投稿
                        </Link>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <Message
              title={
                hasFilters
                  ? "没有符合当前筛选条件的投稿"
                  : "还没有投稿记录，分享一份真题或笔记帮助更多同学吧。"
              }
              action={
                hasFilters ? (
                  <button
                    type="button"
                    className="button"
                    onClick={() => setParams(new URLSearchParams())}
                  >
                    清除筛选
                  </button>
                ) : (
                  <Link className="button primary" to="/upload">
                    <Upload size={16} aria-hidden="true" />
                    投稿学习资料
                  </Link>
                )
              }
            />
          ))}
      </div>
      {results.data && (
        <PageControls
          page={page}
          total={results.data.total}
          onPage={(value) => updateFilter("page", String(value))}
        />
      )}
    </section>
  );
}
