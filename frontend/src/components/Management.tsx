import { visibilityLabels } from "../api/management";
import { reviewLabels } from "../api/resourcePresentation";
import type { ResourceDetail } from "../api/types";

export function ResourceState({ item }: { item: ResourceDetail }) {
  return (
    <p className="resource-meta">
      <span>{reviewLabels[item.review_status]}</span>
      {" · "}
      <span>{visibilityLabels[item.visibility]}</span>
      {item.safety_status !== "passed" && " · 附件检查未通过"}
    </p>
  );
}

export function PageControls({
  page,
  total,
  pageSize = 20,
  onPage,
}: {
  page: number;
  total: number;
  pageSize?: number;
  onPage: (value: number) => void;
}) {
  const pageCount = Math.ceil(total / pageSize);
  if (page <= 1 && pageCount <= 1) return null;
  return (
    <nav className="pagination archive-pagination" aria-label="分页">
      <span>
        共 {total} 条 · 第 {page} / {Math.max(1, pageCount)} 页
      </span>
      <div>
        <button
          className="button"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          上一页
        </button>
        <button
          className="button"
          disabled={page * pageSize >= total}
          onClick={() => onPage(page + 1)}
        >
          下一页
        </button>
      </div>
    </nav>
  );
}

export function Failure({ error }: { error: Error | null }) {
  return error ? (
    <p role="alert" className="error-text">
      {error.message}
    </p>
  ) : null;
}

export function ResourceFeedback({
  item,
}: {
  item: import("../api/generated/api").OwnResource;
}) {
  return (
    <>
      {item.review_reason && <p>审核未通过：{item.review_reason}</p>}
      {item.visibility_reason && <p>下架原因：{item.visibility_reason}</p>}
      {item.safety_reason && <p>附件检查说明：{item.safety_reason}</p>}
    </>
  );
}
