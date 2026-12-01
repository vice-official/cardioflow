import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle,
  FileText,
  Pill,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch } from '../shared/api/client';
import { PatientSummary } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

export const PatientDetailPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const [days, setDays] = useState<number>(14);
  const [data, setData] = useState<PatientSummary | null>(null);
  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [resType, setResType] = useState<'teleconsult' | 'visit_scheduled' | 'false_alarm'>('teleconsult');
  const [note, setNote] = useState('');

  const loadSummary = async () => {
    if (!id) return;
    const res = await apiFetch<PatientSummary>(`/doctor/patients/${id}/summary?days=${days}`);
    setData(res);
  };

  useEffect(() => {
    loadSummary();
  }, [id, days]);

  const handleResolve = async (escId: string) => {
    await apiFetch(`/doctor/escalations/${escId}/resolve`, {
      method: 'PATCH',
      body: JSON.stringify({ resolution_type: resType, doctor_note: note }),
    });
    setResolvingId(null);
    setNote('');
    loadSummary();
  };

  if (!data) {
    return (
      <SidebarLayout>
        <div className="py-20 text-center text-slate-400">Загрузка клинической карты пациента...</div>
      </SidebarLayout>
    );
  }

  return (
    <SidebarLayout>
      <div className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <Link to="/triage" className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-blue-600 mb-2">
            <ArrowLeft className="w-3.5 h-3.5" />
            Назад к очереди триажа
          </Link>
          <h1 className="text-2xl font-bold text-slate-900">
            {data.full_name} <span className="text-base font-normal text-slate-400">• {data.age} лет</span>
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Целевой коридор АД: <strong className="text-slate-700">{data.target_bp.systolic}/{data.target_bp.diastolic} мм рт. ст.</strong> •
            Порог тревоги: {data.alert_threshold.systolic}/{data.alert_threshold.diastolic}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {[7, 14, 30].map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              className={`px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
                days === d ? 'bg-blue-600 text-white shadow-sm' : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
            >
              {d} дней
            </button>
          ))}
          <button
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <FileText className="w-3.5 h-3.5" />
            Выписка PDF
          </button>
        </div>
      </div>

      {/* Active Escalations Banner */}
      {data.active_escalations.map((esc) => (
        <div
          key={esc.id}
          className={`mb-6 p-5 rounded-2xl border ${
            esc.severity === 'red' ? 'bg-rose-50/90 border-rose-200' : 'bg-amber-50/90 border-amber-200'
          }`}
        >
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-start gap-3">
              <ShieldAlert className={`w-5 h-5 mt-0.5 shrink-0 ${esc.severity === 'red' ? 'text-rose-600' : 'text-amber-600'}`} />
              <div>
                <span className="text-xs font-bold uppercase tracking-wider text-slate-700">
                  Активный сигнал: {esc.trigger_rule}
                </span>
                <p className="text-sm text-slate-800 mt-0.5">{esc.description}</p>
              </div>
            </div>

            {resolvingId === esc.id ? (
              <div className="flex flex-wrap items-center gap-2 bg-white p-3 rounded-xl border border-slate-200">
                <select
                  value={resType}
                  onChange={(e) => setResType(e.target.value as any)}
                  className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5"
                >
                  <option value="teleconsult">Проведена телеконсультация</option>
                  <option value="visit_scheduled">Назначен очный визит</option>
                  <option value="false_alarm">Ложная тревога</option>
                </select>
                <input
                  type="text"
                  placeholder="Комментарий врача..."
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5"
                />
                <button
                  onClick={() => handleResolve(esc.id)}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold"
                >
                  Подтвердить
                </button>
              </div>
            ) : (
              <button
                onClick={() => setResolvingId(esc.id)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-800 shrink-0 shadow-sm"
              >
                <CheckCircle className="w-4 h-4 text-emerald-600" />
                Зафиксировать контакт / Закрыть
              </button>
            )}
          </div>
        </div>
      ))}

      {/* Top Grid: 14-day Summary + BP Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <div className="lg:col-span-5 space-y-5">
          <div className="grid grid-cols-2 gap-4">
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
              <span className="text-xs text-slate-400">Среднее утреннее АД</span>
              <div className="text-xl font-bold text-slate-900 mt-1">{data.metrics.avg_morning_bp}</div>
            </div>
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
              <span className="text-xs text-slate-400">Среднее вечернее АД</span>
              <div className="text-xl font-bold text-slate-900 mt-1">{data.metrics.avg_evening_bp}</div>
            </div>
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
              <span className="text-xs text-slate-400">Выполнение замеров</span>
              <div className="text-xl font-bold text-blue-600 mt-1">{data.metrics.measurement_completion_pct}%</div>
            </div>
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
              <span className="text-xs text-slate-400">Пропущено доз</span>
              <div className="text-xl font-bold text-slate-900 mt-1">{data.metrics.missed_doses_count}</div>
            </div>
          </div>

          <div className="p-5 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-blue-600 mb-3">
              <Sparkles className="w-4 h-4" />
              Клиническая сводка ({days} дн.)
            </div>
            <ul className="space-y-2.5 text-sm text-slate-700">
              {data.ai_clinical_highlights.map((bullet, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-blue-500 mt-2 shrink-0" />
                  <span>{bullet}</span>
                </li>
              ))}
            </ul>
            <p className="mt-4 pt-3 border-t border-slate-100 text-[11px] text-slate-400">
              Справочная аналитика: решение о коррекции терапии принимает исключительно лечащий врач.
            </p>
          </div>
        </div>

        <div className="lg:col-span-7 p-6 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-base font-bold text-slate-900">Динамика артериального давления</h2>
              <p className="text-xs text-slate-400">Зеленая зона — целевой коридор систолического АД</p>
            </div>
          </div>
          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data.chart_series} margin={{ top: 10, right: 16, left: -15, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#64748b' }} />
                <YAxis domain={[55, 195]} tick={{ fontSize: 11, fill: '#64748b' }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: '12px' }} />
                <ReferenceArea y1={105} y2={data.target_bp.systolic} fill="#10b981" fillOpacity={0.08} />
                <Line
                  type="monotone"
                  dataKey="sys_morning"
                  name="SYS Утро"
                  stroke="#2563eb"
                  strokeWidth={2.5}
                  dot={{ r: 3 }}
                  connectNulls
                />
                <Line
                  type="monotone"
                  dataKey="sys_evening"
                  name="SYS Вечер"
                  stroke="#f43f5e"
                  strokeWidth={2.5}
                  dot={{ r: 3 }}
                  connectNulls
                />
                <Line
                  type="monotone"
                  dataKey="dia_evening"
                  name="DIA Вечер"
                  stroke="#94a3b8"
                  strokeDasharray="4 4"
                  strokeWidth={2}
                  dot={false}
                  connectNulls
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Bottom Grid: Medications & Adherence Log */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-5 p-6 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
          <div className="flex items-center gap-2 mb-4">
            <Pill className="w-4 h-4 text-blue-600" />
            <h2 className="text-base font-bold text-slate-900">Назначенная схема терапии</h2>
          </div>
          <div className="space-y-3">
            {data.medications.map((m) => (
              <div key={m.id} className="p-3.5 rounded-xl bg-slate-50 border border-slate-100 flex items-center justify-between">
                <div>
                  <div className="font-semibold text-sm text-slate-900">{m.drug_name}</div>
                  <div className="text-xs text-slate-500">Дозировка: {m.dosage}</div>
                </div>
                <span className="px-2.5 py-1 rounded-lg bg-white border border-slate-200 text-xs font-medium text-slate-700">
                  {m.schedule_period === 'morning' ? 'Утро' : 'Вечер'}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-7 p-6 rounded-2xl bg-white border border-slate-200/80 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-4">Журнал пропусков и комментарии пациента</h2>
          {data.missed_logs.length === 0 ? (
            <p className="text-sm text-slate-400 py-6 text-center">За выбранный период пропусков приема препаратов нет</p>
          ) : (
            <div className="space-y-3">
              {data.missed_logs.map((log) => (
                <div key={log.id} className="p-3.5 rounded-xl border border-slate-100 bg-slate-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold text-slate-800">
                      {log.date} ({log.period === 'morning' ? 'Утро' : 'Вечер'}) — {log.drug_name}
                    </div>
                    <p className="text-xs text-slate-600 mt-1">«{log.comment}»</p>
                  </div>
                  <span className="px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-[11px] font-semibold self-start">
                    {log.skip_reason_tag}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </SidebarLayout>
  );
};
