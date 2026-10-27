"use client";

import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";

type Dashboard = {
  queue_size: number;
  guard_events: number;
  edit_rate: number | null;
  reject_reason_top3: { reason: string; count: number }[];
  targets: Record<string, string>;
  note: string;
  auto_send_enabled: boolean;
};

export default function DashboardPage() {
  const [data, setData] = useState<Dashboard | null>(null);
  useEffect(() => {
    void fetch("/api/dashboard")
      .then((response) => response.json())
      .then(setData);
  }, []);
  if (!data) return <p>正在加载看板</p>;
  return (
    <div className="space-y-4">
      <p className="text-sm text-red-600">{data.note}</p>
      <div className="grid gap-4 md:grid-cols-3">
        <Card className="p-4">
          <p className="text-sm">队列</p>
          <p className="text-2xl">{data.queue_size}</p>
        </Card>
        <Card className="p-4">
          <p className="text-sm">红线记录</p>
          <p className="text-2xl">{data.guard_events}</p>
        </Card>
        <Card className="p-4">
          <p className="text-sm">人工修改率</p>
          <p className="text-2xl">{data.edit_rate === null ? "暂无" : `${Math.round(data.edit_rate * 100)}%`}</p>
        </Card>
      </div>
      <Card className="p-4">
        <h2 className="mb-2 font-semibold">驳回理由前三</h2>
        {data.reject_reason_top3.length === 0 ? <p>暂无反馈</p> : null}
        <ul>
          {data.reject_reason_top3.map((item) => (
            <li key={item.reason}>
              {item.reason}：{item.count}
            </li>
          ))}
        </ul>
      </Card>
      <Card className="p-4">
        <h2 className="mb-2 font-semibold">目标值</h2>
        <ul>
          {Object.entries(data.targets).map(([name, value]) => (
            <li key={name}>
              {name}：{value}
            </li>
          ))}
        </ul>
        <p className="mt-2 text-sm">自动发送：{data.auto_send_enabled ? "开启" : "关闭"}</p>
      </Card>
    </div>
  );
}
