/**
 * Главная страница: Drag-and-Drop загрузка пакета документов.
 *
 * Пользователь перетаскивает .pdf, .gge, .xml, .xlsx файлы смет,
 * создаётся новый проект и запускается проверка.
 */
"use client";

import { useCallback, useState } from "react";
import { useDropzone } from "react-dropzone";
import { useRouter } from "next/navigation";
import { UploadCloud, FileCode, FileSpreadsheet, FileText } from "lucide-react";

export default function Home() {
  const router = useRouter();
  const [uploading, setUploading] = useState(false);

  const onDrop = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return;
      setUploading(true);
      try {
        // 1. Создаём проект
        const project = await fetch("/api/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: `Проверка от ${new Date().toLocaleDateString("ru-RU")}`,
            code: `CHK-${Date.now().toString().slice(-6)}`,
          }),
        }).then((r) => r.json());

        // 2. Загружаем файлы по очереди
        for (const file of files) {
          const form = new FormData();
          form.append("file", file);
          await fetch(`/api/files/upload/${project.id}`, { method: "POST", body: form });
        }

        // 3. Переходим на страницу проверки
        router.push(`/project/${project.id}`);
      } finally {
        setUploading(false);
      }
    },
    [router],
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      "application/pdf": [".pdf"],
      "application/xml": [".gge", ".xml"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
      "application/vnd.ms-excel": [".xls"],
    },
  });

  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-slate-50 p-8">
      <div className="text-center mb-8">
        <h1 className="text-3xl font-bold text-slate-900">СметаЭксперт</h1>
        <p className="text-slate-600 mt-2">Загрузите пакет сметной документации для проверки</p>
      </div>

      <div
        {...getRootProps()}
        className="w-full max-w-2xl border-2 border-dashed border-slate-300 rounded-xl p-16 text-center bg-white cursor-pointer hover:border-emerald-500 hover:bg-emerald-50/30 transition-colors"
      >
        <input {...getInputProps()} />
        {uploading ? (
          <div className="text-emerald-600">Загрузка и разбор файлов...</div>
        ) : isDragActive ? (
          <div>
            <UploadCloud className="size-12 text-emerald-500 mx-auto mb-3" />
            <div className="text-lg font-medium text-slate-800">Отпустите файлы здесь</div>
          </div>
        ) : (
          <div>
            <UploadCloud className="size-12 text-slate-400 mx-auto mb-3" />
            <div className="text-lg font-medium text-slate-700 mb-1">Перетащите файлы или нажмите</div>
            <div className="text-sm text-slate-500">PDF, GGE, XML, XLSX — до 20 МБ каждый</div>
          </div>
        )}
      </div>

      <div className="grid grid-cols-3 gap-4 mt-8 w-full max-w-2xl">
        <FormatCard icon={<FileText className="size-6 text-red-500" />} title="PDF" desc="Сканы и электронные сметы" />
        <FormatCard icon={<FileCode className="size-6 text-emerald-500" />} title="GGE/XML" desc="Экспорт из ГрандСметы" />
        <FormatCard icon={<FileSpreadsheet className="size-6 text-blue-500" />} title="Excel" desc="xlsx/xls таблицы" />
      </div>
    </div>
  );
}

function FormatCard({ icon, title, desc }: { icon: React.ReactNode; title: string; desc: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 text-center">
      <div className="flex justify-center mb-2">{icon}</div>
      <div className="text-sm font-medium text-slate-800">{title}</div>
      <div className="text-xs text-slate-500 mt-0.5">{desc}</div>
    </div>
  );
}
