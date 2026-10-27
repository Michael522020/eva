"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";

type Citation = { source_type: string; source_id: string; quote: string };
type Item = {
  message_id: string;
  language: string;
  tier: string;
  score_reasons: string[];
  draft_text: string;
  confidence: number;
  citations: Citation[];
  missing_info: string[];
  risk_flags: string[];
  localize_trace: { step: string; detail: string }[];
  model_name: string;
  prompt_version: string;
  sender: { name?: string; company?: string; country_code?: string; email?: string };
  body_text: string;
  received_at: string;
  channel: string;
  synthetic: boolean;
};

const REASONS = ["价格报错", "价格不该报", "交期不实", "认证说错", "语气不当", "敬语错误", "漏答客户问题", "答非所问", "太长", "CTA 不清", "术语翻错", "单位换算错", "不该自动回复", "其他"];

export default function ReviewPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState(false);
  const [reason, setReason] = useState("其他");
  const [note, setNote] = useState("");
  const [citation, setCitation] = useState("");

  const load = useCallback(async () => {
    const response = await fetch("/api/review/queue");
    const data = await response.json();
    setItems(data.items ?? []);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const current = items[index];
  useEffect(() => {
    setDraft(current?.draft_text ?? "");
    setEditing(false);
    setCitation("");
  }, [current?.message_id, current?.draft_text]);

  const act = useCallback(
    async (action: string, draftFinal?: string) => {
      if (!current) return;
      const response = await fetch(`/api/review/${current.message_id}/${action}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          reviewer: "当前业务员",
          draft_final: draftFinal,
          reject_reason: action === "spam" ? reason : null,
        }),
      });
      const data = await response.json();
      setNote(data.channel ?? "已记录");
      setIndex((value) => Math.min(value + 1, Math.max(items.length - 1, 0)));
    },
    [current, items.length, reason],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.tagName === "INPUT") return;
      if (event.key === "j" || event.key === "J") setIndex((value) => Math.min(value + 1, Math.max(items.length - 1, 0)));
      if (event.key === "k" || event.key === "K") setIndex((value) => Math.max(value - 1, 0));
      if (event.key === "a" || event.key === "A") void act("accept");
      if (event.key === "e" || event.key === "E") setEditing(true);
      if (event.key === "x" || event.key === "X") void act("spam");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [act, items.length]);

  async function openCitation(sourceId: string) {
    const response = await fetch(`/api/citations/${encodeURIComponent(sourceId)}`);
    setCitation(JSON.stringify(await response.json(), null, 2));
  }

  if (!current) {
    return <p>队列是空的。先向接口提交一条询盘。</p>;
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-zinc-600">快捷键：J/K 切换，A 采纳，E 编辑，X 标记垃圾。采纳不需要二次确认。</p>
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap gap-2">
          <Badge>{current.tier || "未分级"} 类</Badge>
          <Badge>{current.sender.country_code}</Badge>
          <Badge>{current.language}</Badge>
          <Badge>{current.channel}</Badge>
          {current.synthetic ? <Badge className="text-red-600">占位样本</Badge> : null}
        </div>
        <p className="text-sm">
          {current.sender.name} / {current.sender.company} · 收到 {current.received_at} · 置信度 {current.confidence} · 模型 {current.model_name} · prompt {current.prompt_version}
        </p>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div>
            <h2 className="mb-2 text-sm font-semibold">客户原文</h2>
            <pre className="whitespace-pre-wrap rounded-md bg-zinc-50 p-3 text-sm">{current.body_text}</pre>
          </div>
          <div>
            <h2 className="mb-2 text-sm font-semibold">Eva 草稿（可直接编辑）</h2>
            <Textarea aria-label="回复草稿" value={draft} onChange={(event) => setDraft(event.target.value)} readOnly={!editing} />
          </div>
        </div>
        <div className="mt-4 space-y-2 text-sm">
          <p>判定依据：{current.score_reasons.join("；") || "无"}</p>
          <p>缺失信息：{current.missing_info.join("；") || "无"}</p>
          <p>红线标记：{current.risk_flags.join("；") || "无"}</p>
          <p>本地化：{current.localize_trace.map((item) => `${item.step}:${item.detail}`).join("；") || "无"}</p>
          <div className="flex flex-wrap gap-2">
            {current.citations.map((item) => (
              <button key={item.source_id} className="underline" type="button" onClick={() => void openCitation(item.source_id)}>
                {item.source_type} {item.quote}
              </button>
            ))}
          </div>
          {citation ? <pre className="overflow-auto rounded bg-zinc-50 p-3 text-xs">{citation}</pre> : null}
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <label className="text-sm" htmlFor="reason">驳回理由</label>
          <select id="reason" value={reason} onChange={(event) => setReason(event.target.value)} className="rounded border px-2 py-1 text-sm">
            {REASONS.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
          <Button type="button" onClick={() => void act("accept")}>采纳并发送</Button>
          <Button type="button" variant="outline" onClick={() => (editing ? void act("edit", draft) : setEditing(true))}>
            {editing ? "编辑后发送" : "编辑"}
          </Button>
          <Button type="button" variant="outline" onClick={() => void act("escalate")}>转人工跟进</Button>
          <Button type="button" variant="danger" onClick={() => void act("spam")}>标记垃圾</Button>
          <Button type="button" variant="outline" onClick={() => void act("regenerate")}>重新生成</Button>
          <Button
            type="button"
            variant="outline"
            onClick={async () => {
              await fetch("/api/review/archive-d", { method: "POST" });
              setNote("已请求归档 D 类");
            }}
          >
            归档 D 类
          </Button>
        </div>
        {note ? <p className="mt-3 text-sm">{note}</p> : null}
      </Card>
    </div>
  );
}
