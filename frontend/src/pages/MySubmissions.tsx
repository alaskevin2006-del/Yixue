import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { Message } from "../components/ui";
import {
  PageControls,
  ResourceState,
  ResourceFeedback,
} from "../components/Management";

export default function MySubmissions() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const query = new URLSearchParams(params);
  query.set("page", String(page));
  query.set("page_size", "20");
  const results = useQuery({
    queryKey: ["my-resources", query.toString()],
    queryFn: ({ signal }) => api.myResources(query.toString(), signal),
  });
  return (
    <section className="standard-page">
      <header className="editorial-header">
        <div>
          <h1>我的投稿</h1>
          <p>查看投稿状态，编辑资料或撤回分享。</p>
        </div>
        <Link className="button primary" to="/upload">
          我要投稿
        </Link>
      </header>
      <form
        className="management-filters"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const next = new URLSearchParams();
          for (const [key, value] of data)
            if (value) next.set(key, String(value));
          setParams(next);
        }}
      >
        <label>
          检索我的投稿
          <input
            className="field"
            name="keyword"
            defaultValue={params.get("keyword") ?? ""}
          />
        </label>
        <label>
          展示状态
          <select
            aria-label="展示状态"
            className="field"
            name="visibility"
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
      </form>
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
      {results.data && (
        <>
          <ul className="resource-list">
            {results.data.items.map((item) => (
              <li className="resource-row" key={item.id}>
                <div className="resource-text">
                  <h2 className="resource-title">
                    <Link
                      to={`/profile/submissions/${encodeURIComponent(item.id)}`}
                    >
                      {item.title}
                    </Link>
                  </h2>
                  <ResourceState item={item} />
                  <ResourceFeedback item={item} />
                  <p className="muted">
                    {item.course.name} ·{" "}
                    {new Date(item.created_at).toLocaleString("zh-CN")}
                  </p>
                </div>
                {item.can_edit && (
                  <Link
                    className="button"
                    to={`/profile/submissions/${encodeURIComponent(item.id)}/edit`}
                  >
                    编辑投稿
                  </Link>
                )}
              </li>
            ))}
          </ul>
          {!results.data.total && <Message title="暂无投稿" />}
          <PageControls
            page={page}
            total={results.data.total}
            onPage={(value) => {
              const next = new URLSearchParams(params);
              next.set("page", String(value));
              setParams(next);
            }}
          />
        </>
      )}
    </section>
  );
}
