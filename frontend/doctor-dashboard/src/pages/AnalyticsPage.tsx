import React, { useEffect, useState } from 'react';
import { BarChart3, CheckCircle2, HeartPulse, ShieldAlert } from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch } from '../shared/api/client';
import { ClinicAnalyticsData } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

export const AnalyticsPage: React.FC = () => {
  const [data, setData] = useState<ClinicAnalyticsData | null>(null);

  useEffect(() => {
    apiFetch<ClinicAnalyticsData>('/doctor/analytics')
      .then(setData)
      .catch(() => {});
  }, []);

  if (!data) {
    return (
      <SidebarLayout>
        <div className="py-20 text-center text-sm text-[#6E6E6A]">Расчёт популяционной аналитики клиники...</div>
      </SidebarLayout>
    );
  }

  return (
    <SidebarLayout>
      <div className="mb-7">
        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-[#0D8A6A] bg-[#10A37F]/10 px-2.5 py-1 rounded-full mb-2">
          <BarChart3 className="w-3.5 h-3.5" />
          Популяционный мониторинг (14 дней)
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-[#171717]">Аналитика и тренды клиники</h1>
        <p className="text-sm text-[#6E6E6A] mt-0.5">
          Контроль целевого коридора АД, регулярность замеров и распределение нагрузки по когорте
        </p>
      </div>

      {/* KPI Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-7">
        <div className="bg-white rounded-3xl border border-[#E6E6E3] p-5">
          <span className="text-xs font-medium text-[#6E6E6A]">Пациентов в программе</span>
          <div className="text-3xl font-semibold text-[#171717] mt-2">{data.kpi.total_patients}</div>
          <span className="text-xs text-[#0D8A6A] mt-1 inline-block">Активный мониторинг</span>
        </div>

        <div className="bg-white rounded-3xl border border-[#E6E6E3] p-5">
          <span className="text-xs font-medium text-[#6E6E6A]">Замеров в целевом коридоре</span>
          <div className="text-3xl font-semibold text-[#0D8A6A] mt-2">{data.kpi.target_control_pct}%</div>
          <span className="text-xs text-[#6E6E6A] mt-1 inline-block">За последние 14 дней</span>
        </div>

        <div className="bg-white rounded-3xl border border-[#E6E6E3] p-5">
          <span className="text-xs font-medium text-[#6E6E6A]">Всего телеметрических замеров</span>
          <div className="text-3xl font-semibold text-[#171717] mt-2">{data.kpi.total_readings_14d}</div>
          <span className="text-xs text-[#6E6E6A] mt-1 inline-block">Утренние и вечерние слоты</span>
        </div>

        <div className="bg-white rounded-3xl border border-[#E6E6E3] p-5">
          <span className="text-xs font-medium text-[#6E6E6A]">Открытых эскалаций</span>
          <div className="text-3xl font-semibold text-rose-600 mt-2">{data.kpi.unresolved_alerts}</div>
          <span className="text-xs text-[#6E6E6A] mt-1 inline-block">Требуют отметки врача</span>
        </div>
      </div>

      {/* Charts Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 bg-white rounded-3xl border border-[#E6E6E3] p-6">
          <div className="flex items-center gap-2 mb-1">
            <HeartPulse className="w-4 h-4 text-[#10A37F]" />
            <h2 className="text-base font-semibold text-[#171717]">Среднее АД по когорте (динамика по дням)</h2>
          </div>
          <p className="text-xs text-[#6E6E6A] mb-5">Систолическое и диастолическое давление по всем активным пациентам</p>

          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data.trend_series} margin={{ top: 10, right: 16, left: -15, bottom: 0 }}>
                <defs>
                  <linearGradient id="sysGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10A37F" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="#10A37F" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#EFEFEC" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#6E6E6A' }} />
                <YAxis domain={[60, 175]} tick={{ fontSize: 11, fill: '#6E6E6A' }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: '12px' }} />
                <Area
                  type="monotone"
                  dataKey="avg_sys"
                  name="Среднее SYS"
                  stroke="#10A37F"
                  strokeWidth={2.5}
                  fill="url(#sysGrad)"
                />
                <Area
                  type="monotone"
                  dataKey="avg_dia"
                  name="Среднее DIA"
                  stroke="#52524E"
                  strokeWidth={2}
                  fillOpacity={0}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="lg:col-span-5 bg-white rounded-3xl border border-[#E6E6E3] p-6">
          <div className="flex items-center gap-2 mb-1">
            <CheckCircle2 className="w-4 h-4 text-[#10A37F]" />
            <h2 className="text-base font-semibold text-[#171717]">Дисциплина замеров по пациентам (%)</h2>
          </div>
          <p className="text-xs text-[#6E6E6A] mb-5">Процент выполненных плановых слотов за 14 дней</p>

          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.patient_bars} margin={{ top: 10, right: 12, left: -20, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#EFEFEC" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#6E6E6A' }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#6E6E6A' }} />
                <Tooltip />
                <Bar dataKey="adherence_pct" name="Выполнение (%)" fill="#171717" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </SidebarLayout>
  );
};
