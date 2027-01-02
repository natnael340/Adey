"use client";

import { ResourceFormType } from "@/app/types/types";
import React, { ChangeEvent } from "react";
import {
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import ProgressBar from "./ProgressBar";

export const RESOURCE_FILES =
  ".pdf,.txt,.md,.markdown,.csv,.json,.html,.htm";

type PropTypes = {
  error?: string;
  form: ResourceFormType;
  updateForm: (value: ResourceFormType) => void;
  saveChanges: () => void;
  uploadPercent: number | null;
};
const ResourceForm = ({
  error,
  form,
  updateForm,
  saveChanges,
  uploadPercent,
}: PropTypes) => {
  const isUploading = uploadPercent !== null;
  const canSave = form.name.trim() && form.document && !isUploading;

  const handleFileUpload = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files?.[0]) {
      updateForm({ ...form, document: e.target.files[0] });
    }
  };

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>Add Resource</DialogTitle>
      </DialogHeader>

      <div className="grid w-full max-w-sm items-center gap-1.5">
        <Label htmlFor="resource_name">Name</Label>
        <Input
          type="text"
          id="resource_name"
          disabled={isUploading}
          placeholder="About XYZ LLC."
          className="w-full"
          value={form.name}
          onChange={(e) => updateForm({ ...form, name: e.target.value })}
        />
      </div>
      <div className="grid w-full max-w-sm items-center gap-1.5">
        <Label htmlFor="resource_file">File</Label>
        <Input
          type="file"
          id="resource_file"
          disabled={isUploading}
          accept={RESOURCE_FILES}
          onChange={(e) => handleFileUpload(e)}
          className="w-full"
        />
      </div>
      <div className="flex w-full max-w-sm items-start gap-2">
        <Checkbox
          id="resource_internal"
          disabled={isUploading}
          className="mt-0.5"
          checked={!!form.is_internal}
          onCheckedChange={(checked) =>
            updateForm({ ...form, is_internal: checked === true })
          }
        />
        <div className="space-y-1">
          <Label htmlFor="resource_internal">Internal document</Label>
          <p className="text-xs text-slate-500">
            Never used in customer answers. To hide only part of a file, put
            that part between [internal] and [/internal] before you upload it.
          </p>
        </div>
      </div>

      {isUploading && (
        <div className="space-y-1.5">
          <ProgressBar label="Upload" percent={uploadPercent} />
          <p className="text-xs text-slate-500">
            You can close this window. The upload continues while this page is
            open.
          </p>
        </div>
      )}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <DialogFooter>
        <Button disabled={!canSave} onClick={saveChanges}>
          {isUploading ? "Uploading..." : "Create resource"}
        </Button>
      </DialogFooter>
    </DialogContent>
  );
};

export default ResourceForm;
