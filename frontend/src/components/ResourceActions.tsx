import { refreshManagement } from "../api/management";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { OwnResource } from "../api/generated/api";
import { Failure, ResourceState } from "./Management";

export default function ResourceActions({
  item,
  mode,
}: {
  item: OwnResource;
  mode: "own" | "admin";
}) {
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const action = useMutation({
    mutationFn: (
      kind: "withdraw" | "approve" | "reject" | "publish" | "hide",
    ) => {
      if ((kind === "reject" || kind === "hide") && !reason.trim())
        throw new Error("请填写操作原因");
      if (kind === "withdraw") return api.withdrawResource(item.id);
      if (kind === "approve" || kind === "reject")
        return api.reviewResource(item.id, {
          decision: kind === "approve" ? "approved" : "rejected",
          reason: reason.trim() || null,
        });
      return api.resourceVisibility(item.id, {
        visibility: kind === "publish" ? "published" : "hidden",
        reason: reason.trim() || null,
      });
    },
    onSuccess: async () => {
      setConfirm(false);
      await refreshManagement(queryClient);
    },
  });
  return (
    <section className="panel management-actions" aria-label="资料操作">
      <ResourceState item={item} />
      {item.can_edit && (
        <Link
          className="button"
          to={`${mode === "own" ? "/profile/submissions" : "/admin/resources"}/${encodeURIComponent(item.id)}/edit`}
        >
          {mode === "own" ? "编辑投稿" : "编辑资料"}
        </Link>
      )}
      {mode === "own" ? (
        <>
          {item.can_withdraw &&
            (!confirm ? (
              <button className="button" onClick={() => setConfirm(true)}>
                撤回投稿
              </button>
            ) : (
              <div className="withdraw-confirm">
                <p>撤回后其他同学将无法访问，不能自行重新上架。确认撤回？</p>
                <button
                  className="button"
                  disabled={action.isPending}
                  onClick={() => action.mutate("withdraw")}
                >
                  确认撤回
                </button>
                <button
                  className="button"
                  disabled={action.isPending}
                  onClick={() => setConfirm(false)}
                >
                  取消撤回
                </button>
              </div>
            ))}
          {item.visibility === "withdrawn" && (
            <p className="muted">资料已撤回，编辑不会恢复公开。</p>
          )}
        </>
      ) : (
        <>
          <label className="form-field">
            操作原因
            <input
              className="field"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={2000}
            />
          </label>
          <p className="muted">
            原因将展示给投稿人，请勿填写邮箱、内部路径或异常诊断。
          </p>
          <div className="management-buttons">
            <button
              className="button"
              disabled={
                action.isPending ||
                item.visibility === "withdrawn" ||
                item.review_status === "approved"
              }
              onClick={() => action.mutate("approve")}
            >
              通过审核
            </button>
            <button
              className="button"
              disabled={action.isPending || item.review_status === "rejected"}
              onClick={() => action.mutate("reject")}
            >
              拒绝审核
            </button>
            <button
              className="button"
              disabled={
                action.isPending ||
                item.visibility !== "hidden" ||
                item.review_status === "rejected" ||
                item.safety_status !== "passed"
              }
              onClick={() => action.mutate("publish")}
            >
              上架资料
            </button>
            <button
              className="button"
              disabled={action.isPending || item.visibility !== "published"}
              onClick={() => action.mutate("hide")}
            >
              下架资料
            </button>
          </div>
        </>
      )}
      {action.isPending && <p role="status">正在保存操作…</p>}
      <Failure error={action.error} />
    </section>
  );
}
