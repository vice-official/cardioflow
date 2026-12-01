import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Search,
  Sparkles,
} from 'lucide-react';
import { apiFetch } from '../shared/api/client';
import { Severity, TriagePatientItem } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

export const TriagePage: React.FC = () => {
  const [counts, setCounts] = useState({ red: 0, yellow: 0, green: 0 });
  const [items, setItems] = useState<TriagePatientItem[]>([]);
  const [filter, setFilter] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);

  const loadTriage = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (filter !== 'all') params.set('severity', filter);
      if (search.trim()) params.set('search', search.trim());
      const res = await apiFetch<{ counts: { red: number; yellow: number; green: number }; items: TriagePatientItem[] }>(
        `/doctor/triage?${params.toString()}`
      );
      setCounts(res.counts);
      setItems(res.items);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadTriage();
  }, [filter, search]);

  const badgeMap: Record<Severity, { label: string; dot: string; cls: string }> = {
    red: { label: 'Срочно (Red)', dot: 'bg-rose-500', cls: 'bg-rose-50 text-rose-700 border-rose-200/80' },
    yellow: { label: 'Внимание (Yellow)', dot: 'bg-amber-500', cls: 'bg-amber-50 text-amber-800 border-amber-200/80' },
    green: { label: 'Стабильно (Green)', dot: 'bg-[#10A37F]', cls: 'bg-emerald-50 text-[#0D8A6A] border-emerald-200/80' },
  };

  return (
    <SidebarLayout>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-7">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#171717]">Очередь клинического триажа</h1>
          <p className="text-sm text-[#6E6E6A] mt-0.5">
            Приоритезация пациентов по отклонениям АД и приверженности терапии за 14 дней
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <div className="relative w-full sm:w-64">
            <Search className="w-4 h-4 text-[#8E8E89] absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Поиск пациента..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-white border border-[#E5E5E2] rounded-full text-sm placeholder:text-[#9A9A95] focus:outline-none focus:border-[#10A37F]"
            />
          </div>
          <Link
            to="/copilot"
            className="hidden sm:inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#10A37F] hover:bg-[#0D8A6A] text-white text-xs font-semibold transition shadow-2xs"
          >
            <Sparkles className="w-3.5 h-3.5" />
            AI-разбор
          </Link>
        </div>
      </div>

      {/* GPT Health Soft Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-7">
        <button
          onClick={() => setFilter(filter === 'red' ? 'all' : 'red')}
          className={`text-left p-5 rounded-3xl bg-white border transition ${
            filter === 'red' ? 'border-rose-500 ring-2 ring-rose-500/10' : 'border-[#E6E6E3] hover:border-rose-300'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-rose-700">Требуют внимания (Red)</span>
            <span className="w-8 h-8 rounded-2xl bg-rose-50 flex items-center justify-center text-rose-600">
              <AlertCircle className="w-4 h-4" />
            </span>
          </div>
          <div className="text-3xl font-semibold text-[#171717] mt-3">{counts.red}</div>
          <p className="text-xs text-[#6E6E6A] mt-1">АД &gt;= 160/100 или жалоба на побочный эффект</p>
        </button>

        <button
          onClick={() => setFilter(filter === 'yellow' ? 'all' : 'yellow')}
          className={`text-left p-5 rounded-3xl bg-white border transition ${
            filter === 'yellow'
              ? 'border-amber-500 ring-2 ring-amber-500/10'
              : 'border-[#E6E6E3] hover:border-amber-300'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-amber-700">Тренд / Пропуски (Yellow)</span>
            <span className="w-8 h-8 rounded-2xl bg-amber-50 flex items-center justify-center text-amber-600">
              <Clock className="w-4 h-4" />
            </span>
          </div>
          <div className="text-3xl font-semibold text-[#171717] mt-3">{counts.yellow}</div>
          <p className="text-xs text-[#6E6E6A] mt-1">Рост АД +10 мм рт. ст. или пропуски доз</p>
        </button>

        <button
          onClick={() => setFilter(filter === 'green' ? 'all' : 'green')}
          className={`text-left p-5 rounded-3xl bg-white border transition ${
            filter === 'green'
              ? 'border-[#10A37F] ring-2 ring-[#10A37F]/10'
              : 'border-[#E6E6E3] hover:border-[#10A37F]/50'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#0D8A6A]">Стабильные (Green)</span>
            <span className="w-8 h-8 rounded-2xl bg-emerald-50 flex items-center justify-center text-[#10A37F]">
              <CheckCircle2 className="w-4 h-4" />
            </span>
          </div>
          <div className="text-3xl font-semibold text-[#171717] mt-3">{counts.green}</div>
          <p className="text-xs text-[#6E6E6A] mt-1">В целевом коридоре и без пропусков терапии</p>
        </button>
      </div>

      {/* Patient Table */}
      <div className="bg-white rounded-3xl border border-[#E6E6E3] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#EFEFEC] text-[11px] font-semibold uppercase tracking-wider text-[#8E8E89] bg-[#F9F9F8]">
                <th className="py-3.5 px-5">Пациент</th>
                <th className="py-3.5 px-4">Статус</th>
                <th className="py-3.5 px-4">Последнее АД</th>
                <th className="py-3.5 px-4">Цель</th>
                <th className="py-3.5 px-4">Дисциплина (14 дн.)</th>
                <th className="py-3.5 px-4">Триггер / Причина</th>
                <th className="py-3.5 px-5 text-right">Карта</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFEFEC] text-sm">
              {loading ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-[#6E6E6A]">
                    Загрузка когорты пациентов...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-[#6E6E6A]">
                    Пациенты по выбранному фильтру не найдены
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <tr key={item.patient_id} className="hover:bg-[#F9F9F8] transition">
                    <td className="py-4 px-5">
                      <div className="font-semibold text-[#171717]">{item.full_name}</div>
                      <div className="text-xs text-[#6E6E6A]">{item.age} лет</div>
                    </td>
                    <td className="py-4 px-4">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
                          badgeMap[item.severity].cls
                        }`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full ${badgeMap[item.severity].dot}`} />
                        {badgeMap[item.severity].label}
                      </span>
                    </td>
                    <td className="py-4 px-4">
                      <span className="font-semibold text-[#171717]">{item.last_bp}</span>
                      {item.last_pulse && <span className="text-xs text-[#6E6E6A] ml-1.5">♥ {item.last_pulse}</span>}
                    </td>
                    <td className="py-4 px-4 text-[#6E6E6A]">{item.target_bp}</td>
                    <td className="py-4 px-4">
                      <div className="flex items-center gap-2">
                        <div className="w-16 h-1.5 bg-[#EFEFEC] rounded-full overflow-hidden">
                          <div
                            className="h-full bg-[#10A37F] rounded-full"
                            style={{ width: `${item.completion_pct_14d}%` }}
                          />
                        </div>
                        <span className="text-xs font-medium text-[#3A3A37]">{item.completion_pct_14d}%</span>
                      </div>
                      {item.missed_doses_14d > 0 && (
                        <span className="text-[11px] text-amber-700 font-medium">
                          Пропусков доз: {item.missed_doses_14d}
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-4 max-w-xs">
                      {item.top_escalation ? (
                        <p className="text-xs text-[#3A3A37] line-clamp-2">{item.top_escalation.description}</p>
                      ) : (
                        <span className="text-xs text-[#8E8E89]">Отклонений не выявлено</span>
                      )}
                    </td>
                    <td className="py-4 px-5 text-right">
                      <Link
                        to={`/patients/${item.patient_id}`}
                        className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-full bg-[#F3F3F1] hover:bg-[#10A37F]/15 text-[#171717] hover:text-[#0D8A6A] font-medium text-xs transition"
                      >
                        Открыть
                        <ArrowUpRight className="w-3.5 h-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </SidebarLayout>
  );
};
