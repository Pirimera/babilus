import * as React from "react";
import {
  FileInput as FileInputPrimitive,
  FileInputDropzone as FileInputDropzonePrimitive,
  FileInputItem as FileInputItemPrimitive,
  FileInputItemRemove as FileInputItemRemovePrimitive,
  FileInputList as FileInputListPrimitive,
  FileInputTrigger as FileInputTriggerPrimitive,
  type FileInputChange,
} from "@ui-sdk/react/file-input";
import { X } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";

export type FileInputProps = React.ComponentProps<typeof FileInputPrimitive>;
export type FileInputTriggerProps = React.ComponentProps<typeof FileInputTriggerPrimitive>;
export type FileInputDropzoneProps = React.ComponentProps<typeof FileInputDropzonePrimitive>;
export type FileInputListProps = React.ComponentProps<typeof FileInputListPrimitive>;
export type FileInputItemProps = React.ComponentProps<typeof FileInputItemPrimitive>;
export type FileInputItemRemoveProps = React.ComponentProps<typeof FileInputItemRemovePrimitive>;

const fileNames = (files: readonly File[]) => files.map((file) => file.name).join(", ");

/** The UI SDK announcement, in the host's language (`UiLabels.fileInput`). */
function useFileInputAnnouncement() {
  const { fileInput } = useUiLabels();
  return React.useCallback(
    ({ added, removed, rejected }: FileInputChange) => {
      const parts = [
        added.length ? fileInput.added(fileNames(added)) : null,
        removed.length ? fileInput.removed(fileNames(removed)) : null,
        rejected.length ? fileInput.rejected(fileNames(rejected.map((entry) => entry.file))) : null,
      ].filter(Boolean);
      return parts.length ? parts.join(" ") : null;
    },
    [fileInput],
  );
}

/**
 * Holds the files someone chooses, drops or pastes, checks them (`accept`, `maxSize`,
 * `maxFiles`, `validate`) and submits them with a form under `name`. Uploading is the host's.
 * Compose it from `FileInputTrigger`, `FileInputDropzone` and `FileInputList`. For a button
 * that only hands the picked files over, use `FileTrigger`.
 */
function FileInput({ announcement, ...props }: FileInputProps) {
  const localized = useFileInputAnnouncement();
  return <FileInputPrimitive announcement={announcement ?? localized} {...props} />;
}

/** Opens the system file picker. An outline button; pass `render` for another element. */
function FileInputTrigger({ className, render, ...props }: FileInputTriggerProps) {
  return (
    <FileInputTriggerPrimitive
      render={render}
      className={render ? className : cn(buttonVariants({ variant: "outline" }), className)}
      {...props}
    />
  );
}

/** Takes files dropped on it, or pasted while focus is inside. Keep a trigger in or beside it. */
function FileInputDropzone({ className, ...props }: FileInputDropzoneProps) {
  return (
    <FileInputDropzonePrimitive
      className={cn(
        "flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-input bg-background p-6 text-center text-sm text-muted-foreground transition-colors data-[drag-accept]:border-primary data-[drag-accept]:bg-primary/5 data-[drag-reject]:border-destructive data-[drag-reject]:bg-destructive/5 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

/** Renders its child once for each file. Name it with `aria-label`. */
function FileInputList({ className, ...props }: FileInputListProps) {
  return <FileInputListPrimitive className={cn("flex flex-col gap-1.5", className)} {...props} />;
}

/** The file of the item around a part, so the remove button can name itself in the host's language. */
const FileInputItemFileContext = React.createContext<File | null>(null);

function FileInputItem({ className, children, ...props }: FileInputItemProps) {
  return (
    <FileInputItemPrimitive
      className={cn(
        "flex min-w-0 items-center gap-2 rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4 [&_svg]:shrink-0",
        className,
      )}
      {...props}
    >
      {(state) => (
        <FileInputItemFileContext.Provider value={state.file}>
          {typeof children === "function" ? children(state) : children}
        </FileInputItemFileContext.Provider>
      )}
    </FileInputItemPrimitive>
  );
}

/** Removes its item's file. Named "Remove {file}" from `UiLabels.fileInput.remove`. */
function FileInputItemRemove({ className, children, file, "aria-label": ariaLabel, ...props }: FileInputItemRemoveProps) {
  const { fileInput } = useUiLabels();
  const itemFile = React.useContext(FileInputItemFileContext);
  const named = file ?? itemFile;
  return (
    <FileInputItemRemovePrimitive
      file={file}
      aria-label={ariaLabel ?? (named ? fileInput.remove(named.name) : undefined)}
      className={cn(
        buttonVariants({ variant: "ghost", size: "icon-xs" }),
        "ms-auto text-muted-foreground hover:text-destructive",
        className,
      )}
      {...props}
    >
      {children ?? <X aria-hidden="true" />}
    </FileInputItemRemovePrimitive>
  );
}

const NO_FILES: File[] = [];

type FilePickerChecks = Pick<
  FileInputProps,
  "accept" | "multiple" | "directory" | "capture" | "maxFiles" | "maxSize" | "minSize" | "validate" | "onReject" | "disabled"
>;

export type FilePickerProps = FilePickerChecks &
  Pick<FileInputProps, "controller" | "children"> & {
    /** Runs with the files that passed the checks, each time some are picked. */
    onSelect: (files: File[]) => void;
  };

/**
 * The system file picker with no button of its own: open it from anywhere with a controller
 * (`createFileInputController()`, then `controller.open()` in a click or menu handler) and
 * take the picked files in `onSelect`. It keeps nothing, so the same file can be picked
 * again. For a plain button use `FileTrigger`; to show and submit the files use `FileInput`.
 */
function FilePicker({ onSelect, children, ...props }: FilePickerProps) {
  return (
    <FileInputPrimitive
      value={NO_FILES}
      onValueChange={(_, details) => {
        if (details.added.length) onSelect(details.added);
      }}
      // Nothing is held, so there is nothing to announce as added.
      announcement={() => null}
      className="contents"
      {...props}
    >
      {children}
    </FileInputPrimitive>
  );
}

export type FileTriggerProps = Omit<FileInputTriggerProps, "controller" | "onSelect"> &
  FilePickerChecks &
  Pick<FilePickerProps, "onSelect">;

/**
 * A button that opens the file picker and hands the picked files to `onSelect`. It keeps
 * nothing, so the same file can be picked again; use it where the host uploads or reads the
 * file at once. Style it like `FileInputTrigger` (`render={<Button />}` for another look).
 */
function FileTrigger({
  onSelect,
  accept,
  multiple,
  directory,
  capture,
  maxFiles,
  maxSize,
  minSize,
  validate,
  onReject,
  disabled,
  ...props
}: FileTriggerProps) {
  return (
    <FilePicker
      onSelect={onSelect}
      accept={accept}
      multiple={multiple}
      directory={directory}
      capture={capture}
      maxFiles={maxFiles}
      maxSize={maxSize}
      minSize={minSize}
      validate={validate}
      onReject={onReject}
      disabled={disabled}
    >
      <FileInputTrigger {...props} />
    </FilePicker>
  );
}

export {
  FileInput,
  FileInputDropzone,
  FileInputItem,
  FileInputItemRemove,
  FileInputList,
  FileInputTrigger,
  FilePicker,
  FileTrigger,
};
