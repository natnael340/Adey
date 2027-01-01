"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { FileText, Plus, Trash2 } from "lucide-react";
import React, { useContext, useState } from "react";
import ResourceForm from "../../components/ResourceForm";
import { Context } from "./ChatDetailContext";
import { ResourceFormType, ResourceType } from "@/app/types/types";
import Api from "@/app/components/Api";

type ParamType = {
  initialData: ResourceType[];
};

function Resources({ initialData }: ParamType) {
  let { api, identifier } = useContext(Context);

  const [resourceForm, setResourceForm] = useState<ResourceFormType>({
    name: "",
    document: "",
  });
  const [error, setError] = useState("");
  const [resources, setResources] = useState<ResourceType[]>(initialData);
  const [resourceFormModal, setResourceFormModal] = useState(false);

  const fetchResources = async (_api: Api) => {
    try {
      const data = await _api.get_resources(identifier);
      setResources(data.results);
    } catch {
      setError("Could not refresh resources. Reload this page.");
    }
  };

  const createResource = async () => {
    if (api) {
      setError("");
      try {
        const saved = await api.create_resource(identifier, resourceForm);
        // an older backend ignores the internal flag, so never leave the file public
        if (resourceForm.is_internal && !saved.is_internal) {
          await api.remove_resource(identifier, saved.slug);
          throw new Error("internal flag not saved");
        }
        onFormClose(false);
        await fetchResources(api);
      } catch {
        setError("Could not save this resource. Check the name and file and try again.");
      }
    }
  };

  const removeResource = async (resource_slug: string) => {
    if (api) {
      setError("");
      try {
        await api.remove_resource(identifier, resource_slug);
        setResources(resources.filter((res) => res.slug !== resource_slug));
      } catch {
        setError("Could not remove the resource. Try again.");
      }
    }
  };

  const setInternal = async (resource_slug: string, is_internal: boolean) => {
    if (api) {
      setError("");
      try {
        await api.update_resource(identifier, resource_slug, { is_internal });
        await fetchResources(api);
      } catch {
        setError("Could not change who can see this resource. Try again.");
      }
    }
  };

  const onFormClose = (open: boolean) => {
    setError("");
    setResourceFormModal(open);
    if (open) return;
    setResourceForm({
      name: "",
      document: "",
    });
  };

  return (
    <Dialog open={resourceFormModal} onOpenChange={onFormClose}>
      <ResourceForm
        updateForm={setResourceForm}
        form={resourceForm}
        error={error}
        saveChanges={createResource}
      />

      {/* Header */}
      <div className="px-6 py-4 border-b border-slate-100 flex items-center gap-3">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-orange-100 text-orange-600">
          <FileText className="h-5 w-5" />
        </div>
        <div>
          <h3 className="font-semibold text-slate-800">Resources</h3>
          <p className="text-xs text-slate-500">
            Upload documents so your bot can answer questions about them.
          </p>
        </div>
      </div>

      <div className="p-6 space-y-2">
        {error && !resourceFormModal && <p role="alert" className="text-red-700">{error}</p>}
        {resources.length === 0 ? (
          <p className="text-sm text-slate-400 py-2">
            No resources yet. Add a document to give your bot information about your business.
          </p>
        ) : (
          resources.map((resource, index) => (
            <div
              key={index}
              className="p-3 bg-slate-50 rounded-lg"
            >
            <div className="flex flex-wrap items-center justify-between gap-2">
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
              <div className="flex items-center gap-1 shrink-0">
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
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 w-8 p-0 text-slate-400 hover:text-red-600 hover:bg-red-50"
                  aria-label="Remove resource"
                  onClick={() =>
                    removeResource(resource.slug)
                  }
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
            {!resource.is_internal &&
              resource.internal_hint && (
                <div
                  role="alert"
                  className="mt-2 flex items-center justify-between gap-3 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800"
                >
                  <span>
                    {resource.internal_hint === "Unclosed [internal] marker"
                      ? "[internal] is never closed, so everything after it is hidden from customers."
                      : `This looks internal because it contains “${resource.internal_hint}”. Customers can get answers from it.`}
                  </span>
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
