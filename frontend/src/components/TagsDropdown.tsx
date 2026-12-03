import { useEffect, useRef } from "react";
import type { EventideTag, BrowseState } from "../interfaces/interfaces";
import { useAnalytics } from "../hooks/useAnalytics";

type Props = {
  allTags: EventideTag[];
  selectedTags: EventideTag[];
  setBrowse: React.Dispatch<React.SetStateAction<BrowseState>>;
};

export default function TagsDropdown({ allTags, selectedTags, setBrowse }: Props) {
  const tagsRef = useRef<HTMLDetailsElement>(null);
  const { logTagClick } = useAnalytics();

  useEffect(() => {
    const closeOnOutside = (event: PointerEvent) => {
      if (tagsRef.current && !tagsRef.current.contains(event.target as Node)) {
        tagsRef.current.open = false;
      }
    };
    document.addEventListener("pointerdown", closeOnOutside);
    return () => document.removeEventListener("pointerdown", closeOnOutside);
  }, []);

  return (
    <details ref={tagsRef} className="discover-tags-dropdown">
      <summary>Tags{selectedTags.length ? ` · ${selectedTags.length}` : ""}</summary>
      <div className="discover-tags-menu" role="group" aria-label="Filter by topic">
        {allTags.map((tag) => {
          const checked = selectedTags.some((t) => t.id === tag.id);
          return (
            <label key={tag.id}>
              <input
                type="checkbox"
                checked={checked}
                onChange={() => {
                  if (!checked) void logTagClick(tag.id);
                  setBrowse((prev) => ({
                    ...prev,
                    tags: checked
                      ? prev.tags.filter((t) => t.id !== tag.id)
                      : [...prev.tags, tag],
                  }));
                }}
              />
              #{tag.name}
            </label>
          );
        })}
      </div>
    </details>
  );
}
