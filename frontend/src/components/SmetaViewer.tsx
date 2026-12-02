"use client";

import { useReactTable, getCoreRowModel, flexRender } from "@tanstack/react-table";
import type { Position } from "@/lib/api";

const COLUMNS = [
  { accessorKey: "number", header: "№" },
  { accessorKey: "fsnb_code", header: "Шифр ФСНБ" },
  { accessorKey: "name", header: "Наименование" },
  { accessorKey: "unit", header: "Ед." },
  { accessorKey: "quantity", header: "Кол-во" },
  { accessorKey: "unit_cost", header: "Стоим. ед." },
  { accessorKey: "overhead", header: "Накл.%" },
  { accessorKey: "profit", header: "Приб.%" },
  {
    accessorKey: "total",
    header: "Сумма",
    cell: (i) => `${(i.getValue() as number).toFixed(2)} руб.`,
  },
];

/** Виртуализированная таблица сметы. */
export function SmetaViewer({ positions }: { positions: Position[] }) {
  const table = useReactTable({
    data: positions,
    columns: COLUMNS,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="p-4">
      <table className="w-full text-xs">
        <thead className="bg-slate-50 sticky top-0">
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id}>
              {hg.headers.map((h) => (
                <th key={h.id} className="p-2 text-left text-slate-600 font-medium">
                  {flexRender(h.column.columnDef.header, h.getContext())}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="border-t border-slate-100 hover:bg-slate-50">
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="p-2 text-slate-700">
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
