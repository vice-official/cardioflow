import React, { useEffect, useState } from 'react';
import {
  ArrowUp,
  Bot,
  HeartPulse,
  ShieldCheck,
  Sparkles,
  User,
} from 'lucide-react';
import { apiFetch } from '../shared/api/client';
import { CohortPatientItem } from '../entities/patient/types';
import { SidebarLayout } from '../widgets/SidebarLayout';

interface Message {
  role: 'assistant' | 'user';
  content: string;
  badge?: string;
}

export const HealthCopilotPage: React.FC = () => {
  const [patients, setPatients] = useState<CohortPatientItem[]>([]);
  const [selectedPatientId, setSelectedPatientId] = useState<string>('');
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    {
      role: 'assistant',
      content:
        'Здравствуйте! Я клинический AI-ассистент CardioFlow Health. Я анализирую 14-дневную телеметрию АД, пропуски терапии и активные сигналы триажа с соблюдением клинических ограничений. Выберите пациента выше или задайте вопрос по когорте.',
      badge: 'LangGraph + DoctorSummary Guardrails',
    },
  ]);

  useEffect(() => {
    apiFetch<{ patients: CohortPatientItem[] }>('/doctor/cohort')
      .then((res) => setPatients(res.patients))
      .catch(() => {});
  }, []);

  const askCopilot = async (question: string) => {
    if (!question.trim() || loading) return;
    setMessages((prev) => [...prev, { role: 'user', content: question }]);
    setInput('');
    setLoading(true);
    try {
      const res = await apiFetch<{ answer: string; mode: string; patient_name: string | null }>(
        '/doctor/ai/consult',
        {
          method: 'POST',
          body: JSON.stringify({
            prompt: question,
            patient_id: selectedPatientId || null,
          }),
        }
      );
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: res.answer,
          badge: res.patient_name ? `Сводка: ${res.patient_name}` : 'Анализ когорты клиники',
        },
      ]);
    } catch (err: unknown) {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: err instanceof Error ? err.message : 'Не удалось получить ответ от AI-модуля.',
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const quickPrompts = [
    'Покажи пациентов с красными и жёлтыми тревогами',
    'Сформируй 14-дневную сводку по выбранному пациенту',
    'Общий обзор приверженности терапии по всей клинике',
  ];

  return (
    <SidebarLayout>
      <div className="max-w-3xl mx-auto flex flex-col min-h-[calc(100vh-5rem)]">
        {/* Top Context Selector (GPT Health style pill header) */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-5 border-b border-[#E6E6E3]">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-2xl bg-[#10A37F]/12 text-[#0D8A6A] flex items-center justify-center">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-lg font-semibold text-[#171717]">Health AI Ассистент</h1>
              <p className="text-xs text-[#6E6E6A]">Верифицированная клиническая аналитика без автоназначений</p>
            </div>
          </div>

          <select
            value={selectedPatientId}
            onChange={(e) => setSelectedPatientId(e.target.value)}
            className="px-3.5 py-2 rounded-full bg-white border border-[#E5E5E2] text-xs font-medium text-[#171717] focus:outline-none focus:border-[#10A37F]"
          >
            <option value="">Контекст: Вся когорта клиники</option>
            {patients.map((p) => (
              <option key={p.patient_id} value={p.patient_id}>
                Пациент: {p.full_name} ({p.last_bp})
              </option>
            ))}
          </select>
        </div>

        {/* Conversation Feed */}
        <div className="flex-1 py-6 space-y-5 overflow-y-auto">
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={`flex items-start gap-3.5 ${m.role === 'user' ? 'justify-end' : ''}`}
            >
              {m.role === 'assistant' && (
                <div className="w-8 h-8 rounded-full bg-[#10A37F] text-white flex items-center justify-center shrink-0 mt-0.5">
                  <Bot className="w-4 h-4" />
                </div>
              )}

              <div
                className={`max-w-[82%] rounded-3xl px-5 py-4 text-[14.5px] leading-relaxed ${
                  m.role === 'user'
                    ? 'bg-[#171717] text-white'
                    : 'bg-white border border-[#E6E6E3] text-[#171717] shadow-[0_1px_2px_rgba(0,0,0,0.03)]'
                }`}
              >
                {m.badge && (
                  <div className="inline-flex items-center gap-1 text-[11px] font-medium text-[#0D8A6A] bg-[#10A37F]/10 px-2.5 py-0.5 rounded-full mb-2">
                    <HeartPulse className="w-3 h-3" />
                    {m.badge}
                  </div>
                )}
                <div className="whitespace-pre-line">{m.content}</div>
              </div>

              {m.role === 'user' && (
                <div className="w-8 h-8 rounded-full bg-[#E6E6E3] text-[#171717] flex items-center justify-center shrink-0 mt-0.5">
                  <User className="w-4 h-4" />
                </div>
              )}
            </div>
          ))}

          {loading && (
            <div className="flex items-center gap-3 text-xs text-[#6E6E6A] pl-11">
              <span className="w-2 h-2 rounded-full bg-[#10A37F] animate-pulse" />
              Анализирую показатели телеметрии...
            </div>
          )}
        </div>

        {/* Bottom Prompt Composer (GPT Health rounded capsule) */}
        <div className="pt-3 pb-2">
          <div className="flex flex-wrap gap-2 mb-3">
            {quickPrompts.map((qp, i) => (
              <button
                key={i}
                onClick={() => askCopilot(qp)}
                className="px-3.5 py-1.5 rounded-full bg-white hover:bg-[#F3F3F1] border border-[#E5E5E2] text-xs font-medium text-[#3A3A37] transition"
              >
                {qp}
              </button>
            ))}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              askCopilot(input);
            }}
            className="bg-white rounded-3xl border border-[#DFDFDC] shadow-sm p-2 pl-4 flex items-center gap-2 focus-within:border-[#10A37F]"
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Спросите о динамике АД, пропусках доз или сводке пациента..."
              className="flex-1 bg-transparent text-sm text-[#171717] placeholder:text-[#8E8E89] focus:outline-none"
            />
            <button
              type="submit"
              disabled={!input.trim() || loading}
              className="w-9 h-9 rounded-full bg-[#171717] hover:bg-[#10A37F] disabled:opacity-30 text-white flex items-center justify-center transition"
            >
              <ArrowUp className="w-4 h-4" />
            </button>
          </form>

          <div className="flex items-center justify-center gap-1.5 text-[11px] text-[#8E8E89] mt-2.5">
            <ShieldCheck className="w-3.5 h-3.5 text-[#10A37F]" />
            <span>AI-слой защищён политикой clinical_output_policy: диагнозы и изменение доз заблокированы.</span>
          </div>
        </div>
      </div>
    </SidebarLayout>
  );
};
