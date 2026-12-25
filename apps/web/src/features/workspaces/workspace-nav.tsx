import type { WorkspaceOut } from "@knowflow/shared";
import { hasRole } from "@knowflow/shared";
import { FileText, FolderLock, Gauge, House, MessageSquareText, Settings } from "lucide-react";
import { useEffect, useRef } from "react";

import { Link, useLocation } from "@/lib/router";
import { cn } from "@/lib/utils";

const ITEMS = [
  { path: "", label: "Home", icon: House, admin: false },
  { path: "/chat", label: "Assistant", icon: MessageSquareText, admin: false },
  { path: "/documents", label: "Documents", icon: FileText, admin: false },
  { path: "/collections", label: "Collections", icon: FolderLock, admin: false },
  { path: "/admin", label: "Dashboard", icon: Gauge, admin: true },
  { path: "/settings", label: "Settings", icon: Settings, admin: false },
];

export function WorkspaceNav({ workspace }: { workspace: WorkspaceOut }) {
  const { pathname } = useLocation();
  const current = useRef<HTMLLIElement>(null);
  // On small screens the menu scrolls sideways; keep the current page's entry visible.
  useEffect(() => {
    const list = current.current?.parentElement;
    if (list && current.current) list.scrollLeft = current.current.offsetLeft - 48;
  }, [pathname]);
  const base = `/w/${workspace.id}`;
  return (
    <nav aria-label="Workspace" className="order-last -mx-4 min-w-0 basis-[calc(100%+2rem)] lg:order-none lg:mx-0 lg:basis-auto">
      <ul className="flex overflow-x-auto px-2 [scrollbar-width:none] lg:flex-col lg:gap-0.5 lg:overflow-visible lg:px-0">
        {ITEMS.filter((item) => !item.admin || hasRole(workspace.role, "admin")).map(({ path, label, icon: Icon }) => {
          const href = `${base}${path}`;
          const active = path === "" ? pathname === base : pathname === href || pathname.startsWith(`${href}/`);
          return (
            <li key={label} ref={active ? current : undefined}>
              <Link
                to={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex h-11 items-center gap-2.5 whitespace-nowrap border-b-[3px] px-3 text-sm font-medium lg:h-10 lg:rounded-md lg:border-0 lg:px-2.5",
                  "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-white",
                  active
                    ? "border-mark text-white lg:bg-white lg:font-semibold lg:text-frame"
                    : "border-transparent text-frame-muted hover:text-white lg:hover:bg-frame-raised",
                )}
              >
                <Icon className="size-[18px] max-lg:hidden" aria-hidden="true" />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
