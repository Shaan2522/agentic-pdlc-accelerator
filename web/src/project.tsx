import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Project } from "./api/client";

interface ProjectContextValue {
  projectId: string | null;
  projects: Project[];
  setProjectId: (id: string) => void;
}

const ProjectContext = createContext<ProjectContextValue>({ projectId: null, projects: [], setProjectId: () => {} });

const STORAGE_KEY = "hve.projectId";

function readStored(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function ProjectProvider({ children }: { children: ReactNode }) {
  const { data: projects = [] } = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const [projectId, setProjectIdState] = useState<string | null>(readStored);

  useEffect(() => {
    if (projects.length && (!projectId || !projects.some((p) => p.id === projectId))) {
      setProjectIdState(projects[0].id);
    }
  }, [projects, projectId]);

  const setProjectId = (id: string) => {
    setProjectIdState(id);
    try {
      localStorage.setItem(STORAGE_KEY, id);
    } catch {
      /* storage unavailable */
    }
  };
  return <ProjectContext.Provider value={{ projectId, projects, setProjectId }}>{children}</ProjectContext.Provider>;
}

export const useProject = () => useContext(ProjectContext);

const ACTOR_KEY = "hve.actor";
export function useActor(): [string, (v: string) => void] {
  const [actor, setActor] = useState<string>(() => {
    try {
      return localStorage.getItem(ACTOR_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const update = (v: string) => {
    setActor(v);
    try {
      localStorage.setItem(ACTOR_KEY, v);
    } catch {
      /* storage unavailable */
    }
  };
  return [actor, update];
}
