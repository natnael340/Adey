"use client";

import { ChevronsUpDown } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SidebarMenuButton } from "@/components/ui/sidebar";
import {
  currentWorkspace,
  selectWorkspace,
  workspaceName,
} from "@/app/components/workspace";
import { WorkspaceType } from "@/app/types/types";

type PropType = {
  workspaces: WorkspaceType[];
  selected: string | undefined;
};

export default function WorkspaceSwitcher({ workspaces, selected }: PropType) {
  const current = currentWorkspace(workspaces, selected);
  if (!current) return null;
  const name = workspaceName(current);

  if (workspaces.length === 1) {
    return (
      <p
        className="truncate px-3 py-1.5 text-sm font-medium text-slate-700"
        title={name}
      >
        {name}
      </p>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton
          aria-label={`Workspace: ${name}`}
          className="h-9 px-3 rounded-lg text-slate-700 hover:bg-slate-100"
        >
          <span className="flex-1 truncate font-medium" title={name}>
            {name}
          </span>
          <ChevronsUpDown className="text-slate-400" />
        </SidebarMenuButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-56 rounded-xl p-1.5">
        <DropdownMenuRadioGroup
          value={current.identifier}
          onValueChange={selectWorkspace}
        >
          {workspaces.map((workspace) => (
            <DropdownMenuRadioItem
              key={workspace.identifier}
              value={workspace.identifier}
              className="rounded-lg py-2 cursor-pointer"
            >
              <span className="truncate">{workspaceName(workspace)}</span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
