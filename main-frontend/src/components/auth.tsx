'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { useRouter } from 'next/navigation';

export function notifyAuthChange(): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new Event('fb-auth-change'));
}

type AuthUser = {
  id: string;
  email: string;
  firstName: string;
  lastName?: string;
  imageUrl: string | null;
};

export function useUser() {
  const [user, setUser] = useState<AuthUser | undefined>(undefined);
  const [isLoaded, setIsLoaded] = useState(false);

  const loadSession = useCallback(async () => {
    try {
      const res = await fetch('/api/auth/session', {
        credentials: 'include',
        cache: 'no-store',
      });
      if (!res.ok) {
        setUser(undefined);
        return;
      }
      const data = await res.json();
      const sessionUser = data?.user as
        | { id: string; email: string; name?: string; image?: string | null }
        | undefined;

      if (!sessionUser) {
        setUser(undefined);
        return;
      }

      const fullName = sessionUser.name ?? '';
      const parts = fullName.trim().split(/\s+/).filter(Boolean);

      setUser({
        id: sessionUser.id,
        email: sessionUser.email,
        firstName: parts[0] || '',
        lastName: parts.slice(1).join(' ') || undefined,
        imageUrl: sessionUser.image ?? null,
      });
    } catch {
      setUser(undefined);
    } finally {
      setIsLoaded(true);
    }
  }, []);

  useEffect(() => {
    void loadSession();
  }, [loadSession]);

  useEffect(() => {
    const handler = () => {
      setIsLoaded(false);
      void loadSession();
    };
    window.addEventListener('fb-auth-change', handler);
    return () => {
      window.removeEventListener('fb-auth-change', handler);
    };
  }, [loadSession]);

  return {
    user,
    isLoaded,
    isSignedIn: !!user,
  };
}

export function SignedIn({ children }: { children: React.ReactNode }) {
  const { isLoaded, isSignedIn } = useUser();
  if (!isLoaded || !isSignedIn) return null;
  return <>{children}</>;
}

export function SignedOut({ children }: { children: React.ReactNode }) {
  const { isLoaded, isSignedIn } = useUser();
  if (!isLoaded || isSignedIn) return null;
  return <>{children}</>;
}

export function SignInButton({
  mode,
  forceRedirectUrl,
  children,
}: {
  mode?: 'redirect' | 'modal';
  forceRedirectUrl?: string;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={forceRedirectUrl ? `/sign-in?redirect=${encodeURIComponent(forceRedirectUrl)}` : '/sign-in'}
    >
      {children}
    </Link>
  );
}

export function UserButton({ size = 36 }: { size?: number }) {
  const { user } = useUser();
  if (!user) return null;

  return (
    <Link href="/setting" title="Account">
      {user.imageUrl ? (
        <Image
          src={user.imageUrl}
          alt={user.firstName || 'User'}
          width={size}
          height={size}
          unoptimized
          className="rounded-lg object-cover"
        />
      ) : (
        <span
          className="flex items-center justify-center rounded-lg bg-blue-600 font-semibold text-white"
          style={{ width: size, height: size }}
        >
          {(user.firstName || 'U').charAt(0).toUpperCase()}
        </span>
      )}
    </Link>
  );
}

export function SignOutButton({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [signingOut, setSigningOut] = useState(false);

  async function handleSignOut() {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await fetch('/api/auth/sign-out', {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({}),
      });
    } finally {
      notifyAuthChange();
      router.push('/');
      router.refresh();
      setSigningOut(false);
    }
  }

  return (
    <button type="button" onClick={handleSignOut} disabled={signingOut}>
      {children}
    </button>
  );
}
