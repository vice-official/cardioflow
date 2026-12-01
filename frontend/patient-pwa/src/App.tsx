import React, { useState } from 'react';
import { getPatientToken } from './shared/api/client';
import { EnrollPage } from './pages/EnrollPage';
import { TodayPage } from './pages/TodayPage';

export const App: React.FC = () => {
  const [authed, setAuthed] = useState<boolean>(Boolean(getPatientToken()));

  if (!authed) {
    return <EnrollPage onSuccess={() => setAuthed(true)} />;
  }

  return <TodayPage />;
};
