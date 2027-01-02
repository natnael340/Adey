"use client";

import { useEffect, useRef, useState } from "react";
import { Users } from "lucide-react";
import Api from "@/app/components/Api";
import { InviteType, MemberType, StaffAccess } from "@/app/types/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { freshToken } from "../messages/useAgentSocket";
import InviteDialog, { SWITCHES } from "./InviteDialog";

type PropType = {
  initialMembers: MemberType[];
  initialInvites: InviteType[];
  token: string;
};

const list =
  "divide-y divide-slate-100 rounded-xl border border-slate-200/60 bg-white";
const row = "flex flex-col gap-3 p-4 sm:flex-row sm:items-center";
const danger = "text-red-700 hover:bg-red-50 hover:text-red-700";

export default function Team({
  initialMembers,
  initialInvites,
  token,
}: PropType) {
  const [members, setMembers] = useState(initialMembers);
  const [invites, setInvites] = useState(initialInvites);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState("");
  const [mounted, setMounted] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => setMounted(true), []);

  const getApi = async () => new Api((await freshToken()) ?? token);

  const save = async (
    request: (api: Api) => Promise<void>,
    failed: string
  ): Promise<boolean> => {
    setBusy(true);
    setError("");
    try {
      await request(await getApi());
      return true;
    } catch {
      setError(failed);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const setAccess = (id: number, access: Partial<StaffAccess>) =>
    setMembers((prev) =>
      prev.map((member) => (member.id === id ? { ...member, ...access } : member))
    );

  const change = async (
    { id, email }: MemberType,
    access: keyof StaffAccess,
    on: boolean
  ) => {
    if (busy) return;
    setAccess(id, { [access]: on });
    const saved = await save(
      (api) => api.update_member(id, { [access]: on }),
      `Could not change what ${email} can do. Reload the page and try again.`
    );
    if (!saved) setAccess(id, { [access]: !on });
  };

  const remove = async ({ id, email }: MemberType) => {
    const saved = await save(
      (api) => api.remove_member(id),
      `Could not remove ${email}. Reload the page and try again.`
    );
    if (!saved) return;
    setMembers((prev) => prev.filter((member) => member.id !== id));
    heading.current?.focus();
  };

  const cancel = async ({ identifier }: InviteType) => {
    const saved = await save(
      (api) => api.cancel_invite(identifier),
      "Could not cancel the invite. Reload the page and try again."
    );
    if (!saved) return;
    setInvites((prev) => prev.filter((i) => i.identifier !== identifier));
    heading.current?.focus();
  };

  const copy = async ({ identifier }: InviteType) => {
    const link = `${window.location.origin}/invite/${identifier}`;
    setError("");
    try {
      await navigator.clipboard.writeText(link);
      setCopied(identifier);
    } catch {
      setError(`Could not copy the link. Copy it from here: ${link}`);
    }
  };

  // the API has already replaced an earlier invite to this address
  const addInvite = (invite: InviteType) =>
    setInvites((prev) => [
      ...prev.filter(
        ({ email }) =>
          !email || email.toLowerCase() !== invite.email.toLowerCase()
      ),
      invite,
    ]);

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-sky-400 to-sky-500 text-white shadow-sm">
            <Users className="h-5 w-5" />
          </div>
          <div>
            <h1
              ref={heading}
              tabIndex={-1}
              className="text-2xl font-semibold text-slate-800 outline-none"
            >
              Team
            </h1>
            <p className="text-sm text-slate-500">
              Choose who can use this workspace and what they can do
            </p>
          </div>
        </div>
        <InviteDialog getApi={getApi} onInvited={addInvite} />
      </div>

      {error && (
        <p
          role="alert"
          className="break-words rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}

      <section aria-labelledby="members" className="space-y-3">
        <div>
          <h2 id="members" className="font-semibold text-slate-800">
            People
          </h2>
          <p className="text-sm text-slate-500">
            Everyone needs at least one of Chats and Manage bots.
          </p>
        </div>
        <ul className={list}>
          {members.map((member) => (
            <li key={member.id} className={row}>
              <p className="min-w-0 flex-1 break-words text-sm font-medium text-slate-800">
                {member.email}
              </p>
              {member.is_admin ? (
                <Badge variant="secondary" className="self-start sm:self-auto">
                  Admin
                </Badge>
              ) : (
                <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
                  {SWITCHES.map(({ access, label }) => (
                    <label
                      key={access}
                      className="flex items-center gap-2 text-sm text-slate-700"
                    >
                      <Switch
                        aria-label={`${label} for ${member.email}`}
                        checked={member[access]}
                        // the last one that is on
                        disabled={SWITCHES.every(
                          (other) =>
                            other.access === access || !member[other.access]
                        )}
                        // not disabled while saving, which would take the focus away
                        aria-disabled={busy}
                        className={cn(busy && "opacity-50")}
                        onCheckedChange={(on) => change(member, access, on)}
                      />
                      {label}
                    </label>
                  ))}
                  <Dialog>
                    <DialogTrigger asChild>
                      <Button
                        variant="ghost"
                        size="sm"
                        className={cn(danger, "-ml-3 sm:ml-0")}
                        aria-label={`Remove ${member.email}`}
                      >
                        Remove
                      </Button>
                    </DialogTrigger>
                    <DialogContent>
                      <DialogHeader className="min-w-0">
                        <DialogTitle className="break-words pr-4 leading-snug">
                          Remove {member.email}?
                        </DialogTitle>
                        <DialogDescription>
                          They lose access to this workspace right away. To let
                          them back in, send a new invite.
                        </DialogDescription>
                      </DialogHeader>
                      <DialogFooter className="gap-2 sm:gap-0">
                        <DialogClose asChild>
                          <Button variant="secondary">Keep</Button>
                        </DialogClose>
                        <DialogClose asChild>
                          <Button
                            variant="destructive"
                            disabled={busy}
                            onClick={() => remove(member)}
                          >
                            Remove
                          </Button>
                        </DialogClose>
                      </DialogFooter>
                    </DialogContent>
                  </Dialog>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="invites" className="space-y-3">
        <h2 id="invites" className="font-semibold text-slate-800">
          Pending invites
        </h2>
        {invites.length === 0 ? (
          <p className="text-sm text-slate-500">No pending invites</p>
        ) : (
          <ul className={list}>
            {invites.map((invite) => {
              const name = invite.email || "Invite link";
              return (
                <li key={invite.identifier} className={row}>
                  <div className="min-w-0 flex-1">
                    <p className="break-words text-sm font-medium text-slate-800">
                      {name}
                    </p>
                    <p className="text-sm text-slate-500">
                      Expires{" "}
                      {new Date(invite.expires_at).toLocaleDateString("en-US", {
                        month: "long",
                        day: "numeric",
                        // the server doesn't know the reader's time zone
                        ...(mounted ? {} : { timeZone: "UTC" }),
                      })}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => copy(invite)}
                    >
                      <span aria-live="polite">
                        {copied === invite.identifier ? "Copied" : "Copy link"}
                      </span>
                      <span className="sr-only">for {name}</span>
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className={danger}
                      disabled={busy}
                      aria-label={`Cancel the invite for ${name}`}
                      onClick={() => cancel(invite)}
                    >
                      Cancel
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
