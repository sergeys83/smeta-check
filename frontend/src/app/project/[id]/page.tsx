/**
 * Страница проверки проекта: просмотр смет + протокол ошибок.
 */
"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { SmetaViewer } from "@/components/SmetaViewer";
import { ValidationLog } from "@/components/ValidationLog";
import { PdfPreview } from "@/components/PdfPreview";
import { api } from "@/lib/api";

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();

  const { data: project } = useQuery({ queryKey: ["project", id], queryFn: () => api.getProject(id) });
  const { data: positions } = useQuery({
    queryKey: ["positions", id],
    queryFn: () => api.listPositions(id),
  });

  if (!project) return <div className="p-8">Загрузка...</div>;

  return (
    <div className="flex flex-col h-screen">
      <header className="h-14 border-b border-slate-200 bg-white px-4 flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-slate-900">{project.name}</div>
          <div className="text-xs text-slate-500">Шифр: {project.code}</div>
        </div>
      </header>
      <div className="flex-1 grid grid-cols-12 gap-0 overflow-hidden">
        <section className="col-span-8 border-r border-slate-200 overflow-auto">
          {project && <SmetaViewer positions={positions ?? []} />}
        </section>
        <aside className="col-span-4 overflow-auto bg-slate-50">
          <ValidationLog projectId={id} />
        </aside>
      </div>
    </div>
  );
}
