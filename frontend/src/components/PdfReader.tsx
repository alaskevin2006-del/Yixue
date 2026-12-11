// The legacy bundle supplies PDF.js browser polyfills (including Map upsert).
import {
  getDocument,
  GlobalWorkerOptions,
} from "pdfjs-dist/legacy/build/pdf.mjs";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Message } from "./ui";

GlobalWorkerOptions.workerSrc = workerUrl;

const DEFAULT_PAGE_SIZE = { width: 595, height: 842 };

function computeDisplaySize(
  natural: { width: number; height: number },
  stageWidth: number,
  zoom: number,
) {
  const safeStageWidth = Math.max(240, stageWidth);
  const displayScale =
    (Math.min(safeStageWidth / natural.width, 1.35) * zoom) / 100;
  return {
    scale: displayScale,
    width: Math.max(1, Math.round(natural.width * displayScale)),
    height: Math.max(1, Math.round(natural.height * displayScale)),
  };
}

function PdfPage({
  pdf,
  page,
  stageWidth,
  zoom,
  defaultSize,
  active,
  registerNode,
}: {
  pdf: PDFDocumentProxy;
  page: number;
  stageWidth: number;
  zoom: number;
  defaultSize: { width: number; height: number };
  active: boolean;
  registerNode: (page: number, node: HTMLDivElement | null) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [naturalSize, setNaturalSize] = useState<{
    width: number;
    height: number;
  } | null>(null);
  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );

  const display = useMemo(
    () => computeDisplaySize(naturalSize ?? defaultSize, stageWidth, zoom),
    [naturalSize, defaultSize, stageWidth, zoom],
  );

  const setRef = useCallback(
    (node: HTMLDivElement | null) => {
      registerNode(page, node);
    },
    [page, registerNode],
  );

  useEffect(() => {
    const element = canvasRef.current;
    if (!active || !element || stageWidth < 1) {
      if (element && !active) {
        element.width = 0;
        element.height = 0;
      }
      return;
    }

    let mounted = true;
    let render: RenderTask | undefined;
    setStatus("loading");

    async function draw() {
      if (!element) return;
      const sheet = await pdf.getPage(page);
      if (!mounted) return;
      const base = sheet.getViewport({ scale: 1 });
      const size = { width: base.width, height: base.height };
      setNaturalSize((prev) =>
        prev && prev.width === size.width && prev.height === size.height
          ? prev
          : size,
      );
      const target = computeDisplaySize(size, stageWidth, zoom);
      const density = Math.min(
        window.devicePixelRatio || 1,
        2,
        Math.sqrt(12_000_000 / Math.max(1, target.width * target.height)),
      );
      const pixels = sheet.getViewport({ scale: target.scale * density });
      element.width = Math.max(1, Math.round(pixels.width));
      element.height = Math.max(1, Math.round(pixels.height));
      element.style.width = `${target.width}px`;
      element.style.height = `${target.height}px`;
      render = sheet.render({ canvas: element, viewport: pixels });
      await render.promise;
      if (mounted) setStatus("ready");
    }

    void draw().catch((cause: unknown) => {
      const name = (cause as { name?: string } | null)?.name;
      if (mounted && name !== "RenderingCancelledException") {
        setStatus("error");
      }
    });

    return () => {
      mounted = false;
      render?.cancel();
    };
  }, [pdf, page, stageWidth, zoom, active]);

  return (
    <div
      ref={setRef}
      className="pdf-page-sheet"
      data-page={page}
      style={{ width: `${display.width}px`, minHeight: `${display.height}px` }}
    >
      {(!active || status === "idle" || status === "loading") && (
        <div className="pdf-page-placeholder" aria-hidden="true">
          <span>第 {page} 页</span>
        </div>
      )}
      {status === "error" && (
        <Message title={`第 ${page} 页暂时无法显示，可尝试缩放或下载文件。`} />
      )}
      <canvas
        ref={canvasRef}
        hidden={!active || status !== "ready"}
        role="img"
        aria-label={`PDF 第 ${page} 页`}
      />
    </div>
  );
}

export function PdfReader({
  url,
  onError,
}: {
  url: string;
  onError: (error: unknown) => void;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [defaultSize, setDefaultSize] = useState(DEFAULT_PAGE_SIZE);
  const [currentPage, setCurrentPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [zoom, setZoom] = useState(100);
  const [stageWidth, setStageWidth] = useState(0);
  const [nearPages, setNearPages] = useState<Set<number>>(() => new Set([1, 2]));
  const stageRef = useRef<HTMLDivElement>(null);
  const pageNodesRef = useRef(new Map<number, HTMLDivElement>());

  const registerNode = useCallback(
    (page: number, node: HTMLDivElement | null) => {
      if (node) pageNodesRef.current.set(page, node);
      else pageNodesRef.current.delete(page);
    },
    [],
  );

  useEffect(() => {
    let mounted = true;
    const task = getDocument({ url, useWasm: false });
    void task.promise
      .then(async (document) => {
        if (!mounted) return;
        try {
          const first = await document.getPage(1);
          if (!mounted) return;
          const vp = first.getViewport({ scale: 1 });
          setDefaultSize({ width: vp.width, height: vp.height });
        } catch {
          // Keep A4 default aspect ratio if first page pre-check fails.
        }
        setPdf(document);
        setCurrentPage(1);
        setPageInput("1");
        setNearPages(
          new Set(
            Array.from(
              { length: Math.min(3, document.numPages) },
              (_, i) => i + 1,
            ),
          ),
        );
      })
      .catch((error: unknown) => {
        if (mounted) onError(error);
      });
    return () => {
      mounted = false;
      void task.destroy().catch(() => undefined);
    };
  }, [url, onError]);

  useEffect(() => {
    const area = stageRef.current;
    if (!area) return;
    const updateWidth = () => {
      const style = window.getComputedStyle(area);
      const padX =
        parseFloat(style.paddingLeft || "0") +
        parseFloat(style.paddingRight || "0");
      setStageWidth(Math.max(240, Math.floor(area.clientWidth - padX)));
    };
    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(area);
    return () => observer.disconnect();
  }, []);

  // Observe near-viewport pages for smooth lazy rendering while scrolling.
  useEffect(() => {
    if (!pdf || stageWidth < 1) return;
    const observer = new IntersectionObserver(
      (entries) => {
        setNearPages((prev) => {
          const next = new Set(prev);
          let changed = false;
          for (const entry of entries) {
            const num = Number((entry.target as HTMLElement).dataset.page);
            if (!num) continue;
            if (entry.isIntersecting) {
              if (!next.has(num)) {
                next.add(num);
                changed = true;
              }
            } else if (next.has(num)) {
              next.delete(num);
              changed = true;
            }
          }
          return changed ? next : prev;
        });
      },
      { rootMargin: "1100px 0px 1100px 0px", threshold: 0 },
    );

    for (const node of pageNodesRef.current.values()) {
      observer.observe(node);
    }
    return () => observer.disconnect();
  }, [pdf, stageWidth]);

  // Track current visible page while user scrolls vertically.
  useEffect(() => {
    if (!pdf) return;
    let frame = 0;
    const syncCurrentPage = () => {
      frame = 0;
      const anchorY = Math.max(150, Math.round(window.innerHeight * 0.35));
      let bestPage = 1;
      let bestDistance = Infinity;
      for (const [num, node] of pageNodesRef.current.entries()) {
        const rect = node.getBoundingClientRect();
        if (rect.top <= anchorY && rect.bottom >= anchorY) {
          bestPage = num;
          bestDistance = 0;
          break;
        }
        const distance =
          rect.top > anchorY ? rect.top - anchorY : anchorY - rect.bottom;
        if (distance < bestDistance) {
          bestDistance = distance;
          bestPage = num;
        }
      }
      setCurrentPage((prev) => {
        if (prev !== bestPage) setPageInput(String(bestPage));
        return bestPage;
      });
    };

    const onScroll = () => {
      if (!frame) frame = window.requestAnimationFrame(syncCurrentPage);
    };

    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [pdf]);

  const scrollToPage = useCallback(
    (targetPage: number) => {
      if (!pdf) return;
      const clamped = Math.min(pdf.numPages, Math.max(1, Math.round(targetPage)));
      setCurrentPage(clamped);
      setPageInput(String(clamped));
      const node = pageNodesRef.current.get(clamped);
      if (node) {
        const top =
          node.getBoundingClientRect().top + window.scrollY - 128;
        window.scrollTo({
          top: Math.max(0, top),
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
            ? "auto"
            : "smooth",
        });
      }
    },
    [pdf],
  );

  const pages = useMemo(
    () => (pdf ? Array.from({ length: pdf.numPages }, (_, i) => i + 1) : []),
    [pdf],
  );

  return (
    <div className="pdf-reader panel">
      {pdf && (
        <div className="pdf-controls" aria-label="PDF 阅读工具栏">
          <button
            type="button"
            className="button"
            disabled={currentPage <= 1}
            onClick={() => scrollToPage(currentPage - 1)}
          >
            上一页
          </button>
          <form
            className="pdf-page-jump"
            onSubmit={(event) => {
              event.preventDefault();
              const parsed = Number(pageInput);
              if (Number.isFinite(parsed)) scrollToPage(parsed);
              else setPageInput(String(currentPage));
            }}
          >
            <span>第</span>
            <input
              type="text"
              inputMode="numeric"
              className="field pdf-page-input"
              aria-label="跳转到页码"
              value={pageInput}
              onChange={(event) =>
                setPageInput(event.target.value.replace(/[^0-9]/g, ""))
              }
              onBlur={() => {
                const parsed = Number(pageInput);
                if (
                  pageInput &&
                  Number.isFinite(parsed) &&
                  parsed !== currentPage
                ) {
                  scrollToPage(parsed);
                } else {
                  setPageInput(String(currentPage));
                }
              }}
            />
            <span role="status" aria-live="polite">
              / {pdf.numPages} 页
            </span>
          </form>
          <button
            type="button"
            className="button"
            disabled={currentPage >= pdf.numPages}
            onClick={() => scrollToPage(currentPage + 1)}
          >
            下一页
          </button>
          <select
            className="field pdf-zoom-select"
            aria-label="预览缩放"
            value={zoom}
            onChange={(event) => setZoom(Number(event.target.value))}
          >
            <option value={75}>75%</option>
            <option value={100}>适合宽度</option>
            <option value={125}>125%</option>
            <option value={150}>150%</option>
            <option value={200}>200%</option>
          </select>
        </div>
      )}
      <div className="pdf-stage" ref={stageRef}>
        {!pdf && <Message title="正在加载 PDF…" busy />}
        {pdf && stageWidth > 0 && (
          <div className="pdf-pages">
            {pages.map((pageNum) => {
              const shouldRender =
                nearPages.has(pageNum) ||
                Math.abs(pageNum - currentPage) <= 2;
              return (
                <PdfPage
                  key={pageNum}
                  pdf={pdf}
                  page={pageNum}
                  stageWidth={stageWidth}
                  zoom={zoom}
                  defaultSize={defaultSize}
                  active={shouldRender}
                  registerNode={registerNode}
                />
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
