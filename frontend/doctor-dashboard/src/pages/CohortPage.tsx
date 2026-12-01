import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowUpRight,
  Copy,
  Check,
  Phone,
  Pill,
  Plus,
  Search,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { apiFetch } from '../shared/api/client';
import { CohortPatientItem, Severity } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

export const CohortPage: React.FC = () => {
  const [patients, setPatients] = useState<CohortPatientItem[]>([]);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [loading, setLoading] = useState(true);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  // Modal state for adding new patient
  const [showAddModal, setShowAddModal] = useState(false);
  const [fullName, setFullName] = useState('');
  const [birthDate, setBirthDate] = useState('1968-04-15');
  const [gender, setGender] = useState('male');
  const [phone, setPhone] = useState('+79995551234');
  const [targetSys, setTargetSys] = useState(130);
  const [targetDia, setTargetDia] = useState(80);
  const [drugMorning, setDrugMorning] = useState('Периндоприл 5 мг');
  const [drugEvening, setDrugEvening] = useState('Амлодипин 5 мг');
  const [creating, setCreating] = useState(false);

  const loadCohort = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set('search', search.trim());
      if (statusFilter !== 'all') params.set('status', statusFilter);
      const res = await apiFetch<{ total: number; patients: CohortPatientItem[] }>(
        `/doctor/cohort?${params.toString()}`
      );
      setPatients(res.patients);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCohort();
  }, [search, statusFilter]);

  const copyInvite = (code: string) => {
    navigator.clipboard?.writeText(code);
    setCopiedCode(code);
    setTimeout(() => setCopiedCode(null), 2000);
  };

  const handleCreatePatient = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    try {
      await apiFetch('/doctor/patients', {
        method: 'POST',
        body: JSON.stringify({
          full_name: fullName,
          birth_date: birthDate,
          gender,
          phone,
          target_sys: Number(targetSys),
          target_dia: Number(targetDia),
          drug_morning: drugMorning,
          drug_evening: drugEvening,
        }),
      });
      setShowAddModal(false);
      setFullName('');
      await loadCohort();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Ошибка добавления пациента');
    } finally {
      setCreating(false);
    }
  };

  const statusPill: Record<Severity, { label: string; dot: string; cls: string }> = {
    red: { label: 'Высокий риск', dot: 'bg-rose-500', cls: 'bg-rose-50 text-rose-700 border-rose-200/80' },
    yellow: { label: 'Наблюдение', dot: 'bg-amber-500', cls: 'bg-amber-50 text-amber-800 border-amber-200/80' },
    green: { label: 'Стабильно', dot: 'bg-[#10A37F]', cls: 'bg-emerald-50 text-[#0D8A6A] border-emerald-200/80' },
  };

  return (
    <SidebarLayout>
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-7">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-medium text-[#0D8A6A] bg-[#10A37F]/10 px-2.5 py-1 rounded-full mb-2">
            <Users className="w-3.5 h-3.5" />
            Реестр пациентов клиники
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#171717]">Когорта клиники</h1>
          <p className="text-sm text-[#6E6E6A] mt-0.5">
            Полный список подключённых пациентов, инвайт-коды PWA и назначенные схемы терапии
          </p>
        </div>

        <button
          onClick={() => setShowAddModal(true)}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-full bg-[#171717] hover:bg-[#2E2E2E] text-white text-sm font-medium transition shadow-xs self-start"
        >
          <UserPlus className="w-4 h-4" />
          Подключить пациента
        </button>
      </div>

      {/* Filter & Search Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-6">
        <div className="flex flex-wrap items-center gap-1.5 bg-[#F3F3F1] p-1 rounded-full border border-[#E6E6E3]">
          {[
            { id: 'all', label: 'Все пациенты' },
            { id: 'red', label: 'Срочные (Red)' },
            { id: 'yellow', label: 'Внимание (Yellow)' },
            { id: 'green', label: 'Стабильные (Green)' },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setStatusFilter(tab.id)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition ${
                statusFilter === tab.id
                  ? 'bg-white text-[#171717] shadow-2xs'
                  : 'text-[#6E6E6A] hover:text-[#171717]'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="w-4 h-4 text-[#8E8E89] absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Поиск по ФИО или телефону..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-2 bg-white border border-[#E5E5E2] rounded-full text-sm placeholder:text-[#9A9A95] focus:outline-none focus:border-[#10A37F]"
          />
        </div>
      </div>

      {/* Patient Cards Grid */}
      {loading ? (
        <div className="py-16 text-center text-sm text-[#6E6E6A]">Загрузка когорты клиники...</div>
      ) : patients.length === 0 ? (
        <div className="bg-white rounded-3xl border border-[#E6E6E3] p-12 text-center">
          <p className="text-base font-medium text-[#171717]">Пациенты не найдены</p>
          <p className="text-sm text-[#6E6E6A] mt-1">Измените параметры фильтра или подключите нового пациента</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {patients.map((p) => (
            <div
              key={p.patient_id}
              className="bg-white rounded-3xl border border-[#E6E6E3] p-5 hover:border-[#CCCCCC] transition flex flex-col justify-between"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="w-11 h-11 rounded-2xl bg-[#F3F3F1] text-[#171717] font-semibold text-sm flex items-center justify-center shrink-0">
                      {p.full_name
                        .split(' ')
                        .slice(0, 2)
                        .map((n) => n[0])
                        .join('')}
                    </div>
                    <div>
                      <h3 className="font-semibold text-[15px] text-[#171717] leading-snug">{p.full_name}</h3>
                      <div className="flex items-center gap-2 text-xs text-[#6E6E6A] mt-0.5">
                        <span>{p.age} лет</span>
                        <span>•</span>
                        <span className="inline-flex items-center gap-1">
                          <Phone className="w-3 h-3" />
                          {p.phone}
                        </span>
                      </div>
                    </div>
                  </div>

                  <span
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
                      statusPill[p.severity].cls
                    }`}
                  >
                    <span className={`w-1.5 h-1.5 rounded-full ${statusPill[p.severity].dot}`} />
                    {statusPill[p.severity].label}
                  </span>
                </div>

                {/* Metrics Strip */}
                <div className="grid grid-cols-3 gap-2.5 my-4 p-3 rounded-2xl bg-[#F9F9F8] border border-[#EFEFEC]">
                  <div>
                    <span className="text-[11px] text-[#6E6E6A] block">Последнее АД</span>
                    <span className="text-sm font-semibold text-[#171717]">{p.last_bp}</span>
                  </div>
                  <div>
                    <span className="text-[11px] text-[#6E6E6A] block">Среднее (14 дн.)</span>
                    <span className="text-sm font-semibold text-[#171717]">{p.avg_bp_14d}</span>
                  </div>
                  <div>
                    <span className="text-[11px] text-[#6E6E6A] block">Дисциплина</span>
                    <span className="text-sm font-semibold text-[#0D8A6A]">{p.completion_pct_14d}%</span>
                  </div>
                </div>

                {/* Medications */}
                <div className="flex flex-wrap items-center gap-1.5 mb-4">
                  <Pill className="w-3.5 h-3.5 text-[#8E8E89] mr-1" />
                  {p.medications.length > 0 ? (
                    p.medications.map((m, i) => (
                      <span
                        key={i}
                        className="px-2.5 py-1 rounded-lg bg-[#F3F3F1] text-[#3A3A37] text-xs font-medium"
                      >
                        {m}
                      </span>
                    ))
                  ) : (
                    <span className="text-xs text-[#8E8E89]">Терапия не назначена</span>
                  )}
                </div>
              </div>

              {/* Footer with Invite Code & Open Card */}
              <div className="pt-3.5 border-t border-[#EFEFEC] flex items-center justify-between gap-2">
                {p.invite_code ? (
                  <button
                    onClick={() => copyInvite(p.invite_code!)}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-[#F3F3F1] hover:bg-[#E7E7E4] text-xs font-mono text-[#3A3A37] transition"
                    title="Скопировать инвайт-код для входа в PWA пациента"
                  >
                    {copiedCode === p.invite_code ? (
                      <Check className="w-3.5 h-3.5 text-[#10A37F]" />
                    ) : (
                      <Copy className="w-3.5 h-3.5 text-[#6E6E6A]" />
                    )}
                    {p.invite_code}
                  </button>
                ) : (
                  <span />
                )}

                <Link
                  to={`/patients/${p.patient_id}`}
                  className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-full bg-[#10A37F]/10 hover:bg-[#10A37F]/20 text-[#0D8A6A] text-xs font-semibold transition"
                >
                  Открыть карту
                  <ArrowUpRight className="w-3.5 h-3.5" />
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Modal: Add Patient */}
      {showAddModal && (
        <div className="fixed inset-0 bg-black/30 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="w-full max-w-lg bg-white rounded-3xl border border-[#E6E6E3] p-6 shadow-xl">
            <div className="flex items-center justify-between mb-5">
              <div>
                <h2 className="text-lg font-semibold text-[#171717]">Новый пациент в когорте</h2>
                <p className="text-xs text-[#6E6E6A]">Автоматически сгенерирует инвайт-код для дневника PWA</p>
              </div>
              <button
                onClick={() => setShowAddModal(false)}
                className="p-2 rounded-full bg-[#F3F3F1] hover:bg-[#E6E6E3] text-[#52524E]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreatePatient} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-[#52524E] mb-1">ФИО пациента</label>
                <input
                  type="text"
                  required
                  placeholder="Иванов Сергей Петрович"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm focus:outline-none focus:border-[#10A37F]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Дата рождения</label>
                  <input
                    type="date"
                    required
                    value={birthDate}
                    onChange={(e) => setBirthDate(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Телефон</label>
                  <input
                    type="tel"
                    required
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Пол</label>
                  <select
                    value={gender}
                    onChange={(e) => setGender(e.target.value)}
                    className="w-full px-3 py-2.5 rounded-xl border border-[#E5E5E2] text-sm bg-white"
                  >
                    <option value="male">Мужской</option>
                    <option value="female">Женский</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Цель SYS</label>
                  <input
                    type="number"
                    value={targetSys}
                    onChange={(e) => setTargetSys(Number(e.target.value))}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Цель DIA</label>
                  <input
                    type="number"
                    value={targetDia}
                    onChange={(e) => setTargetDia(Number(e.target.value))}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Утренний препарат</label>
                  <input
                    type="text"
                    value={drugMorning}
                    onChange={(e) => setDrugMorning(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#52524E] mb-1">Вечерний препарат</label>
                  <input
                    type="text"
                    value={drugEvening}
                    onChange={(e) => setDrugEvening(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#E5E5E2] text-sm"
                  />
                </div>
              </div>

              <div className="pt-2 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2.5 rounded-full text-sm font-medium text-[#6E6E6A] hover:bg-[#F3F3F1]"
                >
                  Отмена
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-full bg-[#10A37F] hover:bg-[#0D8A6A] text-white text-sm font-medium transition"
                >
                  <Plus className="w-4 h-4" />
                  {creating ? 'Создаём...' : 'Создать карту'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </SidebarLayout>
  );
};
