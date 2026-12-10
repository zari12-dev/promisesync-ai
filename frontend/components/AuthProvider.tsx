"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { User } from "@/lib/types";

/** Pages you can reach without being signed in. */
const PUBLIC_PATHS = [
  // Everything a visitor may read before they have an account.
  "/welcome",
  "/how-it-works",
  "/integrations",
  "/security",
  "/about",
  "/request-access",
  "/login",
  "/signup",
  "/forgot-password",
  "/reset-password",
  "/verify-email",
];

interface AuthValue {
  user: User | null;
  loading: boolean;
  setUser: (user: User | null) => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

/**
 * Decides whether a page may render.
 *
 * Asks the API who is signed in, then either shows the page or sends the
 * person to /login. The session itself is an httpOnly cookie, so this only
 * ever learns *who* the user is — it never holds the credential.
 */
export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState<string | null>(null);
  const pathname = usePathname();
  const router = useRouter();

  const isPublic = PUBLIC_PATHS.includes(pathname);

  useEffect(() => {
    let alive = true;

    api
      .me()
      .then((me) => {
        if (alive) {
          setUser(me);
          setOffline(null);
        }
      })
      .catch((error: unknown) => {
        if (!alive) return;
        setUser(null);
        // A 401 is the normal "not signed in" answer. Anything else means the
        // backend is unreachable, which is worth saying out loud.
        if (error instanceof ApiError && error.code === "BACKEND_UNREACHABLE") {
          setOffline(error.message);
        } else {
          setOffline(null);
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
    };
    // Once per load. Navigating between pages must not re-ask the API who we are.
  }, []);

  useEffect(() => {
    if (!loading && !user && !isPublic && !offline) {
      // Somebody who has never been here lands on the front door, not on a
      // password box. Anywhere deeper, they meant to sign in.
      router.replace(pathname === "/" ? "/welcome" : "/login");
    }
  }, [loading, user, isPublic, offline, router, pathname]);

  const signOut = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* already signed out is fine */
    }
    setUser(null);
    router.replace("/login");
  }, [router]);

  const value: AuthValue = { user, loading, setUser, signOut };

  let body: React.ReactNode;
  if (offline) {
    body = (
      <div className="card bg-redbg max-w-[640px] mx-auto mt-16" role="alert">
        <p className="m-0 text-red font-medium">{offline}</p>
        <p className="m-0 mt-2 text-[14px] text-mute">
          Start it from the <code>backend</code> folder, then reload this page.
        </p>
      </div>
    );
  } else if (loading) {
    body = (
      <p className="py-16 text-center text-mute" role="status">
        Loading…
      </p>
    );
  } else if (!user && !isPublic) {
    // The redirect above is already on its way; render nothing meanwhile
    body = null;
  } else {
    body = children;
  }

  return <AuthContext.Provider value={value}>{body}</AuthContext.Provider>;
}
