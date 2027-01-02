"use client";

import { FormEvent, useState } from "react";
import { UserPlus } from "lucide-react";
import Api from "@/app/components/Api";
import { apiFailure } from "@/app/auth/components/utils";
import { InviteType } from "@/app/types/types";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export const SWITCHES = [
  {
    access: "can_chat",
    label: "Chats",
    description: "Read and answer customers",
  },
  {
    access: "can_manage_bots",
    label: "Manage bots",
    description: "Create and change bots, and see how they do",
  },
] as const;

type PropType = {
  getApi: () => Promise<Api>;
  onInvited: (invite: InviteType) => void;
};

export default function InviteDialog({ getApi, onInvited }: PropType) {
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const invite = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const access = {
      can_chat: form.has("can_chat"),
      can_manage_bots: form.has("can_manage_bots"),
    };
    if (!access.can_chat && !access.can_manage_bots)
      return setErrors(["Choose at least one."]);

    setSaving(true);
    setErrors([]);
    try {
      const api = await getApi();
      onInvited(await api.create_invite(String(form.get("email")), access));
      setOpen(false);
    } catch (e) {
      setErrors(apiFailure(e).messages);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setErrors([]);
        setOpen(next);
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <UserPlus />
          Invite
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={invite} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Invite someone to your team</DialogTitle>
            <DialogDescription>
              They join with a link that works once, for 7 days.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="inviteEmail">Email</Label>
            <Input
              id="inviteEmail"
              name="email"
              type="email"
              placeholder="name@company.com"
              autoComplete="off"
              aria-describedby="inviteEmailHint"
            />
            <p id="inviteEmailHint" className="text-xs text-slate-500">
              We send the link here. Leave it empty to copy the link and share
              it yourself.
            </p>
          </div>
          <fieldset className="grid gap-3">
            <legend className="mb-3 text-sm font-medium">
              What can they do?
            </legend>
            {SWITCHES.map(({ access, label, description }) => (
              <div key={access} className="flex items-start gap-2">
                <Checkbox
                  id={access}
                  name={access}
                  defaultChecked={access === "can_chat"}
                  aria-describedby={`${access}_hint`}
                  className="mt-0.5"
                />
                <div className="space-y-1">
                  <Label htmlFor={access}>{label}</Label>
                  <p id={`${access}_hint`} className="text-xs text-slate-500">
                    {description}
                  </p>
                </div>
              </div>
            ))}
          </fieldset>
          {errors.length > 0 && (
            <p role="alert" className="text-sm text-red-700">
              {errors.join(" ")}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={saving}>
              Create invite
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
