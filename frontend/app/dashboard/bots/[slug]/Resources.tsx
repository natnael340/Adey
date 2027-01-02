"use client";

import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { CheckCircle2, FileText, Plus, RefreshCw, Trash2 } from "lucide-react";
import React, { useContext, useState } from "react";
import ProgressBar from "../../components/ProgressBar";
import ResourceForm, { RESOURCE_FILES } from "../../components/ResourceForm";
import { Context } from "./ChatDetailContext";
import { ResourceFormType, ResourceType } from "@/app/types/types";
import { cn } from "@/lib/utils";

const PREVIOUS_ANSWERS = "The previous version keeps answering.";

const stateText = ({ build_status, build_progress, build_error }: ResourceType) => {
  switch (build_status) {
    case "waiting":
      return build_error || "Waiting to start";
    case "building":
      return build_progress ? "Adding to your bot" : "Reading the file";
    case "review":
      return "Looks internal. Choose who can see it.";
    case "live":
      return "Live";
    case "failed":
      return build_error;
  }
};

const BuildState = ({
  resource,
  onRetry,
}: {
  resource: ResourceType;
  onRetry: () => void;
}) => {
  const { name, build_status, build_progress = 0, previous_live } = resource;
  switch (build_status) {
    case "waiting":
    case "building":
      return (
        <div className="mt-2 space-y-1.5 text-xs text-slate-600">
          <div className="flex justify-between gap-3">
            <span>{stateText(resource)}</span>
            {build_progress > 0 && <span>{build_progress}%</span>}
          </div>
          <ProgressBar label={`Progress of ${name}`} percent={build_progress} />
          {previous_live && <p>{PREVIOUS_ANSWERS}</p>}
        </div>
      );
    case "live":
      return (
        <p
          className="mt-1 flex items-center gap-1.5 text-xs text-emerald-700"
        >
          <CheckCircle2 className="h-3.5 w-3.5" />
          Live
        </p>
      );
    case "failed":
      return (
        <div
          className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-md bg-red-50 px-3 py-2 text-xs text-red-700"
        >
          <span className="min-w-0 flex-1 basis-48">
            {stateText(resource)} {previous_live && PREVIOUS_ANSWERS}
          </span>
          <Button variant="outline" size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      );
    default:
      return null;
  }
};

function Resources() {
  let { api, identifier, resources, refreshResources, pollStatus } = useContext(Context);

  const [resourceForm, setResourceForm] = useState<ResourceFormType>({
    name: "",
    document: "",
  });
  const [error, setError] = useState("");
  const [resourceFormModal, setResourceFormModal] = useState(false);
  const [uploadPercent, setUploadPercent] = useState<number | null>(null);
  const [replacing, setReplacing] = useState<Record<string, number>>({});

  const refresh = async () => {
    try {
      await refreshResources();
    } catch {
      setError("Could not refresh resources. Reload this page.");
    }
  };

  const afterChange = async (saved: ResourceType) => {
    await refresh();
    if (api && !saved.build_status && !saved.is_internal) {
      // the old API only builds when asked
      try {
        await api.build_chatbot(identifier);
      } catch {
        setError("Could not add this document to your bot. Reload this page and try again.");
      }
    }
  };

  const createResource = async () => {
    if (api) {
      setError("");
      setUploadPercent(0);
      let saved: ResourceType;
      try {
        saved = await api.create_resource(identifier, resourceForm, setUploadPercent);
        // an older backend ignores the internal flag, so never leave the file public
        if (resourceForm.is_internal && !saved.is_internal) {
          await api.remove_resource(identifier, saved.slug);
          throw new Error("internal flag not saved");
        }
      } catch {
        setError("Could not save this resource. Check the name and file and try again.");
        return;
      } finally {
        setUploadPercent(null);
      }
      toggleForm(false);
      await afterChange(saved);
    }
  };

  const replaceFile = async (resource: ResourceType, document: File) => {
    if (api) {
      const { slug, name } = resource;
      const setPercent = (percent: number) =>
        setReplacing((current) => ({ ...current, [slug]: percent }));
      setError("");
      setPercent(0);
      try {
        const saved = await api.update_resource(identifier, slug, { document }, setPercent);
        await afterChange(saved);
      } catch {
        setError(`Could not replace the file of “${name}”. Check the file and try again.`);
      } finally {
        setReplacing(({ [slug]: _, ...others }) => others);
      }
    }
  };

  const buildResource = async (resource_slug: string) => {
    if (api) {
      setError("");
      try {
        await api.build_resource(identifier, resource_slug);
        await refresh();
      } catch {
        setError("Could not add this document to your bot. Try again.");
      }
    }
  };

  const removeResource = async (resource_slug: string) => {
    if (api) {
      setError("");
      try {
        await api.remove_resource(identifier, resource_slug);
        await refresh();
      } catch {
        setError("Could not remove the resource. Try again.");
      }
    }
  };

  const setInternal = async (resource_slug: string, is_internal: boolean) => {
    if (api) {
      setError("");
      try {
        const saved = await api.update_resource(identifier, resource_slug, { is_internal });
        await afterChange(saved);
      } catch {
        setError("Could not change who can see this resource. Try again.");
      }
    }
  };

  const toggleForm = (open: boolean) => {
    setError("");
    setResourceFormModal(open);
  };

  const onFormToggle = (open: boolean) => {
    toggleForm(open);
    // a running upload goes on behind the closed form
    if (uploadPercent === null) setResourceForm({ name: "", document: "" });
  };

  return (
    <Dialog open={resourceFormModal} onOpenChange={onFormToggle}>
      <ResourceForm
        updateForm={setResourceForm}
        form={resourceForm}
        error={error}
        saveChanges={createResource}
        uploadPercent={uploadPercent}
      />

      {/* Header */}
      <div className="px-6 py-4 border-b border-slate-100 flex items-center gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-orange-100 text-orange-600">
          <FileText className="h-5 w-5" />
        </div>
        <div>
          <h3 className="font-semibold text-slate-800">Resources</h3>
          <p className="text-xs text-slate-500">
            Upload documents so your bot can answer questions about them. Changes go live on their own.
          </p>
        </div>
      </div>

      <div className="p-6 space-y-2">
        {error && !resourceFormModal && <p role="alert" className="text-red-700">{error}</p>}
        {pollStatus !== "ok" && (
          <p role="alert" className="text-sm text-amber-700">
            {pollStatus === "loggedOut"
              ? "Progress updates stopped. Refresh the page to see them."
              : "Connection lost. Reconnecting…"}
          </p>
        )}
        {resources.length === 0 ? (
          <p className="text-sm text-slate-400 py-2">
            No resources yet. Add a document to give your bot information about your business.
          </p>
        ) : (
          resources.map((resource) => (
            <div
              key={resource.slug}
              className="p-3 bg-slate-50 rounded-lg"
            >
            {/* always here, because a screen reader announces changes, not new elements */}
            <span role="status" className="sr-only">
              {resource.name}:{" "}
              {resource.slug in replacing
                ? "Uploading the new file"
                : resource.is_internal
                  ? "Internal"
                  : stateText(resource)}
            </span>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <a
                href={resource.document}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-2 text-sm font-medium text-slate-700 hover:text-slate-900 max-w-full truncate"
              >
                <FileText className="h-4 w-4 text-slate-400 shrink-0" />
                <span className="truncate">
                  {resource.name}
                </span>
                {resource.is_internal && (
                  <Badge variant="secondary">Internal</Badge>
                )}
              </a>
              <div className="flex flex-wrap items-center gap-1 sm:shrink-0">
                {resource.is_internal && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setInternal(resource.slug, false)
                    }
                  >
                    Show to customers
                  </Button>
                )}
                <label
                  className={cn(
                    buttonVariants({ variant: "ghost", size: "sm" }),
                    "cursor-pointer text-slate-500 focus-within:ring-1 focus-within:ring-ring",
                    resource.slug in replacing && "pointer-events-none opacity-50"
                  )}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Replace file
                  <input
                    type="file"
                    className="sr-only"
                    aria-label={`Replace file of ${resource.name}`}
                    accept={RESOURCE_FILES}
                    disabled={resource.slug in replacing}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file) replaceFile(resource, file);
                      // so the same file can be chosen again
                      e.target.value = "";
                    }}
                  />
                </label>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 w-8 p-0 text-slate-400 hover:text-red-600 hover:bg-red-50"
                  aria-label={`Remove resource ${resource.name}`}
                  onClick={() =>
                    removeResource(resource.slug)
                  }
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
            {resource.slug in replacing ? (
              <div className="mt-2 space-y-1.5 text-xs text-slate-600">
                <span>Uploading the new file</span>
                <ProgressBar
                  label={`Upload of ${resource.name}`}
                  percent={replacing[resource.slug]}
                />
              </div>
            ) : (
              !resource.is_internal && (
                <BuildState
                  resource={resource}
                  onRetry={() => buildResource(resource.slug)}
                />
              )
            )}
            {!resource.is_internal &&
              resource.internal_hint &&
              ["review", "live", undefined].includes(resource.build_status) && (
                <div
                  className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800"
                >
                  <span className="min-w-0 flex-1 basis-48">
                    {resource.internal_hint === "Unclosed [internal] marker"
                      ? "[internal] is never closed, so everything after it is hidden from customers."
                      : `This looks internal because it contains “${resource.internal_hint}”. ${
                          resource.build_status !== "review"
                            ? "Customers can get answers from it."
                            : resource.previous_live
                              ? `Choose who can see it. ${PREVIOUS_ANSWERS}`
                              : "Customers can't get answers from it until you choose."
                        }`}
                  </span>
                  {resource.build_status === "review" && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => buildResource(resource.slug)}
                    >
                      Show to customers
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setInternal(resource.slug, true)
                    }
                  >
                    Mark as internal
                  </Button>
                </div>
              )}
            </div>
          ))
        )}

        <DialogTrigger asChild>
          <Button
            variant="outline"
            size="sm"
            className="w-full mt-2"
          >
            <Plus className="h-4 w-4 mr-1.5" />
            Add Resource
          </Button>
        </DialogTrigger>
      </div>
    </Dialog>
  );
}

export default Resources;
