"use client";

import React, { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import { ChatContainer } from '@/components/chat/ChatContainer';
import { useSafety } from '@/app/context/SafetyContext';

function ChatPageContent() {
  const searchParams = useSearchParams();
  const { state } = useSafety();
  const city = searchParams.get('city') || state.safetyData?.city || 'Delhi';

  return <ChatContainer key={city} initialCity={city} />;
}

export default function ChatPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-bg-primary" />}>
      <ChatPageContent />
    </Suspense>
  );
}
