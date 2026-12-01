import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Bell, CheckCircle2, ShieldAlert } from 'lucide-react';
import { apiFetch } from '../shared/api/client';
import { ClinicAnalyticsData } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

export const EscalationsPage: React.FC = () => {
  const [items, setItems] = useState<ClinicAnalyticsData['escalations_history']>([]);
  const [filter, setFilter] = useState<'all' | 'open' | 'resolved'>('all');

  const loadHistory = async () => {
    const res = await apiFetch<ClinicAnalyticsData>('/doctor/analytics');
    setItems(res.escalations_history);
  };

  useEffect(() => {
    loadHistory();
  }, []);

  const filtered = items.filter((i) => {
    if (filter === 'open') return !i.is_resolved;
    if (filter === 'resolved') return i.is_resolved;
    return true;
  });

  return (
    <SidebarLayout>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-7">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-medium text-rose-700 bg-rose-500/10 px-2.5 py-1 rounded-full mb-2">
            <Bell className="w-3.5 h-3.5" />
            Клинический аудит и RED-сигналы
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#171717]">Журнал сигналов и эскалаций</h1>
          <p className="text-sm text-[#6E6E6A] mt-0.5">
            История срабатываний детерминированных правил АД и жалоб из чата с AI-агентом
          </p>
        </div>

        <div className="flex items-center gap-1.5 bg-[#F3F3F1] p-1 rounded-full border border-[#E6E6E3] self-start">
          {[
            { id: 'all', label: 'Все' },
            { id: 'open', label: 'Активные' },
            { id: 'resolved', label: 'Обработанные' },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setFilter(t.id as any)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition ${
                filter === t.id ? 'bg-white text-[#171717] shadow-2xs' : 'text-[#6E6E6A]'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        {filtered.length === 0 ? (
          <div className="bg-white rounded-3xl border border-[#E6E6E3] p-12 text-center text-sm text-[#6E6E6A]">
            Сигналов по выбранному фильтру не найдено
          </div>
        ) : (
          filtered.map((esc) => (
            <div
              key={esc.id}
              className="bg-white rounded-3xl border border-[#E6E6E3] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="flex items-start gap-3.5">
                <div
                  className={`w-10 h-10 rounded-2xl flex items-center justify-center shrink-0 ${
                    esc.severity === 'red'
                      ? 'bg-rose-50 text-rose-600'
                      : 'bg-amber-50 text-amber-600'
                  }`}
                >
                  <ShieldAlert className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-[15px] text-[#171717]">{esc.patient_name}</span>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded-md bg-[#F3F3F1] text-[#52524E]">
                      {esc.trigger_rule}
                    </span>
                    {esc.is_resolved ? (
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-[#0D8A6A] bg-emerald-50 px-2.5 py-0.5 rounded-full">
                        <CheckCircle2 className="w-3 h-3" />
                        Закрыто
                      </span>
                    ) : (
                      <span className="text-xs font-medium text-rose-700 bg-rose-50 px-2.5 py-0.5 rounded-full">
                        Требует реакции
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-[#3A3A37] mt-1">{esc.description}</p>
                  {esc.doctor_note && (
                    <p className="text-xs text-[#6E6E6A] mt-1.5 bg-[#F9F9F8] px-3 py-1.5 rounded-xl border border-[#EFEFEC]">
                      Решение врача: {esc.doctor_note}
                    </p>
                  )}
                </div>
              </div>

              <Link
                to={`/patients/${esc.patient_id}`}
                className="inline-flex items-center gap-1 px-4 py-2 rounded-full bg-[#F3F3F1] hover:bg-[#E7E7E4] text-xs font-semibold text-[#171717] shrink-0 self-start sm:self-center transition"
              >
                В карту
                <ArrowUpRight className="w-3.5 h-3.5" />
              </Link>
            </div>
          ))
        )}
      </div>
    </SidebarLayout>
  );
};
