"use client";

import { FormEvent, useEffect, useState } from "react";
import { signOut } from "next-auth/react";
import Api from "@/app/components/Api";
import Button from "@/app/components/brand/Button";
import {
  forgetInvite,
  rememberInvite,
  selectWorkspace,
} from "@/app/components/workspace";
import {
  AuthCard,
  FormMessage,
  SubmitButton,
  control,
  textLink,
} from "@/app/auth/components/ui";
import { INVITE_GONE, inviteFailure } from "@/app/auth/components/utils";
import { AuthErrorMessage } from "@/app/types/types";
import { cn } from "@/lib/utils";

type PropType = {
  identifier: string;
  workspace?: string;
  failure?: AuthErrorMessage;
  token?: string;
  email?: string;
};

const button = cn(control, "py-0 text-sm");

export default function InviteCard({
  identifier,
  workspace,
  failure: loadFailure,
  token,
  email,
}: PropType) {
  const [failure, setFailure] = useState(loadFailure);
  const [joining, setJoining] = useState(false);
  const signedIn = !!token;
  const gone = failure?.code === INVITE_GONE.code;
  const open = workspace !== undefined && !gone;

  useEffect(() => {
    if (signedIn || gone) forgetInvite();
  }, [signedIn, gone]);

  const join = async (event: FormEvent) => {
    event.preventDefault();
    setJoining(true);
    setFailure(undefined);
    try {
      // the page's own token: another tab may have signed in as someone else
      const api = new Api(token ?? "");
      selectWorkspace((await api.accept_invite(identifier)).identifier);
    } catch (e) {
      setFailure(inviteFailure(e));
      setJoining(false);
    }
  };

  // a full page load, so the router can't show this page again from its cache after signing in
  const leaveFor = (path: string) => {
    rememberInvite(identifier);
    window.location.assign(path);
  };

  return (
    <AuthCard
      title={open ? `Join ${workspace || "a team"}` : "Your invitation"}
      subtitle={email && `You're signed in as ${email}`}
    >
      <FormMessage messages={failure?.messages ?? []} />
      {open && email && (
        <form onSubmit={join}>
          <SubmitButton loading={joining} loadingText="Joining…">
            Join
          </SubmitButton>
        </form>
      )}
      {open && !signedIn && (
        <>
          <p className="text-center text-sm">
            Create an account or sign in, and we&apos;ll bring you back here to
            join. If you end up somewhere else, open your invite link again.
          </p>
          <div className="grid gap-3">
            <Button className={button} onClick={() => leaveFor("/auth/signup")}>
              Create an account
            </Button>
            <Button
              variant="secondary"
              className={button}
              onClick={() => leaveFor("/auth/login")}
            >
              Sign in
            </Button>
          </div>
        </>
      )}
      {signedIn && !gone && (
        <Button
          variant="secondary"
          className={button}
          onClick={() => signOut({ callbackUrl: `/invite/${identifier}` })}
        >
          Use another account
        </Button>
      )}
      {(signedIn || gone) && (
        <a href="/dashboard" className={cn(textLink, "text-center text-sm")}>
          Go to your dashboard
        </a>
      )}
    </AuthCard>
  );
}
