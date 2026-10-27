"use client";

import { useEffect, useState } from "react";

type EventRow = {
  message_id: string;
  flag: string;
  detail: string;
  prompt_version: string;
  model: string;
  created_at: string;
};

export default function AuditPage() {
  const [items, setItems] = useState<EventRow[]>([]);
  useEffect(() => {
    void fetch("/api/audit/guard-events")
      .then((response) => response.json())
      .then((data) => setItems(data.items ?? []));
  }, []);
  return (
    <div>
      <h1 className="mb-4 text-lg font-semibold">红线审计</h1>
      {items.length === 0 ? <p>还没有红线命中记录。</p> : null}
      <table className="w-full border-collapse bg-white text-sm">
        <thead>
          <tr className="border-b text-left">
            <th className="p-2">时间</th>
            <th className="p-2">消息</th>
            <th className="p-2">标记</th>
            <th className="p-2">模型</th>
            <th className="p-2">prompt</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={`${item.message_id}-${index}`} className="border-b">
              <td className="p-2">{item.created_at}</td>
              <td className="p-2">{item.message_id}</td>
              <td className="p-2">{item.flag}</td>
              <td className="p-2">{item.model}</td>
              <td className="p-2">{item.prompt_version}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
