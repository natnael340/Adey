"use client";

import { FormEvent, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Api from "@/app/components/Api";
import { WorkspaceType } from "@/app/types/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { freshToken } from "../messages/useAgentSocket";

type PropType = {
  workspace: WorkspaceType;
  suggestedName: string;
  token: string;
  open: boolean;
  onClose: () => void;
};

export default function WorkspaceNameDialog({
  workspace,
  suggestedName,
  token,
  open,
  onClose,
}: PropType) {
  const router = useRouter();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const isNew = !workspace.name;

  // names the workspace on screen, even if another tab has just switched
  const workspaceApi = async () =>
    new Api((await freshToken()) ?? token, workspace.identifier);

  const rename = async (name: string) => {
    await (await workspaceApi()).rename_workspace(name);
    router.refresh();
  };

  const skip = async () => {
    const api = await workspaceApi();
    const { workspaces } = await api.get_user_info();
    // another tab or member may have named it since this page loaded
    const unnamed = workspaces?.some(
      ({ identifier, name }) => identifier === workspace.identifier && !name
    );
    if (unnamed) await api.rename_workspace(suggestedName);
    router.refresh();
  };

  const dismiss = () => {
    if (!open) return;
    setFailed(false);
    onClose();
    // While a typed name is being saved, closing must not replace it with the suggested one.
    // If skipping fails, the dialog returns on the next load.
    if (isNew && !saving) skip().catch(() => {});
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("name")).trim();
    if (!name) return dismiss();

    setSaving(true);
    setFailed(false);
    try {
      await rename(name);
      onClose();
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={dismiss}>
      <DialogContent
        {...(!isNew && { "aria-describedby": undefined })}
        // Without a DialogTrigger, Radix doesn't give the focus back.
        onOpenAutoFocus={() => {
          opener.current = document.activeElement as HTMLElement | null;
        }}
        onCloseAutoFocus={() => opener.current?.focus()}
      >
        <form onSubmit={save} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>
              {isNew ? "Name your workspace" : "Rename workspace"}
            </DialogTitle>
            {isNew && (
              <DialogDescription>
                Usually your business or team name. You can change it later.
              </DialogDescription>
            )}
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="workspaceName">Workspace name</Label>
            <Input
              id="workspaceName"
              name="name"
              defaultValue={workspace.name}
              placeholder={isNew ? suggestedName : undefined}
              maxLength={256}
              required={!isNew}
              pattern={isNew ? undefined : ".*\\S.*"}
              title={isNew ? undefined : "Enter a name"}
              autoComplete="off"
            />
            {failed && (
              <p role="alert" className="text-sm text-red-700">
                Could not save the name. Try again.
              </p>
            )}
          </div>
          <DialogFooter className="gap-2 sm:gap-0">
            {isNew && (
              <Button type="button" variant="secondary" onClick={dismiss}>
                Skip
              </Button>
            )}
            <Button type="submit" disabled={saving}>
              {isNew ? "Continue" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
