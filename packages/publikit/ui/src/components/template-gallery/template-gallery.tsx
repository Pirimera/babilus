import { useMemo, useState, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@publikit/utils';
import { CatalogCard } from '../catalog-card';
import { DrawerSection, ExpandableDrawer, type ExpandableDrawerLayout } from '../expandable-drawer';
import { Button } from '../../parts/button';
import { useUiLabels, useComponentLabels } from '../../labels/ui-labels-context';

export interface TemplateGalleryItem {
  id: string;
  title: string;
  description?: string;
  icon: ReactNode;
  /** Small extra line under the description (e.g. stage count). */
  meta?: ReactNode;
}

export interface TemplateGallerySection {
  id: string;
  title?: string;
  items: TemplateGalleryItem[];
  /** Shown when `items` is empty; the section is hidden without it. */
  emptyLabel?: string;
}

export interface TemplateGalleryLabels {
  apply?: string;
  cancel?: string;
  expand?: string;
  collapse?: string;
  close?: string;
}

export interface TemplateGalleryProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  /** ExpandableDrawer width preference key. */
  storageKey: string;
  sections: TemplateGallerySection[];
  /** Install / create from the selected template. */
  onApply: (item: TemplateGalleryItem) => void | Promise<void>;
  /** True while `onApply` is running; disables the footer. */
  pending?: boolean;
  /** Details for the selected template: side pane when wide, under the list otherwise. */
  renderPreview?: (item: TemplateGalleryItem) => ReactNode;
  /** Overrides the defaults from `UiLabelsProvider`, key by key. */
  labels?: TemplateGalleryLabels;
  className?: string;
}

/**
 * One picker for seed templates (workflow packs, channel templates, request
 * types, page templates, …): select a card, optionally preview it, then apply.
 * Data, copy, and install stay with the consumer.
 */
export function TemplateGallery({
  open,
  onOpenChange,
  title,
  storageKey,
  sections,
  onApply,
  pending = false,
  renderPreview,
  labels: labelsProp,
  className,
}: TemplateGalleryProps) {
  const baseLabels = useUiLabels();
  const galleryLabels = useComponentLabels('templateGallery', labelsProp);
  const labels = {
    ...galleryLabels,
    expand: labelsProp?.expand ?? baseLabels.expand,
    collapse: labelsProp?.collapse ?? baseLabels.collapse,
    close: labelsProp?.close ?? baseLabels.close,
  };
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // Clear the selection when the drawer closes (state adjusted during render).
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (!open) setSelectedId(null);
  }

  const selected = useMemo(
    () =>
      sections.flatMap((section) => section.items).find((item) => item.id === selectedId) ?? null,
    [sections, selectedId],
  );

  const preview = selected && renderPreview ? renderPreview(selected) : null;

  const renderList = ({ wide }: ExpandableDrawerLayout) => (
    <div className="flex flex-col gap-6 p-5">
      {sections.map((section) => {
        if (section.items.length === 0 && !section.emptyLabel) return null;
        const list =
          section.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">{section.emptyLabel}</p>
          ) : (
            <div className={cn('grid min-w-0 gap-4', wide ? 'grid-cols-2 xl:grid-cols-3' : 'grid-cols-1')}>
              {section.items.map((item) => {
                const isSelected = item.id === selectedId;
                return (
                  <CatalogCard
                    key={item.id}
                    logo={item.icon}
                    logoFit="icon"
                    title={item.title}
                    description={item.description}
                    footer={item.meta}
                    accent={isSelected ? 'success' : 'muted'}
                    onClick={() => setSelectedId(item.id)}
                    pressed={isSelected}
                    disabled={pending}
                    className={cn(isSelected && 'ring-2 ring-primary')}
                  />
                );
              })}
            </div>
          );

        return section.title ? (
          <DrawerSection key={section.id} title={section.title}>
            {list}
          </DrawerSection>
        ) : (
          <div key={section.id}>{list}</div>
        );
      })}

      {!wide && preview ? <div className="rounded-xl border border-border p-4">{preview}</div> : null}
    </div>
  );

  return (
    <ExpandableDrawer
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      storageKey={storageKey}
      labels={{ expand: labels.expand, collapse: labels.collapse, close: labels.close }}
      className={className}
      aside={preview ? <div className="p-5">{preview}</div> : undefined}
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {labels.cancel}
          </Button>
          <Button
            type="button"
            disabled={!selected || pending}
            onClick={() => {
              if (selected) void onApply(selected);
            }}
          >
            {pending ? <Loader2 className="me-2 h-4 w-4 animate-spin" /> : null}
            {labels.apply}
          </Button>
        </div>
      }
    >
      {renderList}
    </ExpandableDrawer>
  );
}
