import type { ComponentProps } from "react";
import { FlipHorizontal2, FlipVertical2, RotateCw } from "lucide-react";
import {
  ImageCropper as ImageCropperPrimitive,
  ImageCropperFlip as ImageCropperFlipPrimitive,
  ImageCropperGrid as ImageCropperGridPrimitive,
  ImageCropperHandle as ImageCropperHandlePrimitive,
  ImageCropperRotate as ImageCropperRotatePrimitive,
  ImageCropperZoom as ImageCropperZoomPrimitive,
  ImageCropperImage as ImageCropperImagePrimitive,
  ImageCropperSelection as ImageCropperSelectionPrimitive,
  ImageCropperViewport as ImageCropperViewportPrimitive,
} from "@ui-sdk/react/image-cropper";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";

type ClassName = string | undefined;

type ImageCropperProps = ComponentProps<typeof ImageCropperPrimitive> & { className?: ClassName };

/** Dims while disabled; while the image loads (`data-loading`) it waits, and a failed load (`data-error`) shows a muted frame. */
function ImageCropper({ className, ...props }: ImageCropperProps) {
  return (
    <ImageCropperPrimitive
      className={cn("data-[disabled]:opacity-60 data-[loading]:cursor-progress", className)}
      {...props}
    />
  );
}

type ImageCropperViewportProps = ComponentProps<typeof ImageCropperViewportPrimitive> & { className?: ClassName };

/** Fits the whole image: its ratio comes from the loaded image, its width from the container. */
function ImageCropperViewport({ className, ...props }: ImageCropperViewportProps) {
  return (
    <ImageCropperViewportPrimitive
      className={cn(
        "mx-auto aspect-(--image-cropper-aspect-ratio) max-w-full data-[loading]:animate-pulse data-[loading]:bg-muted data-[error]:min-h-24 data-[error]:rounded-md data-[error]:bg-muted",
        className,
      )}
      {...props}
    />
  );
}

type ImageCropperImageProps = ComponentProps<typeof ImageCropperImagePrimitive> & { className?: ClassName };

function ImageCropperImage(props: ImageCropperImageProps) {
  return <ImageCropperImagePrimitive {...props} />;
}

type ImageCropperSelectionProps = ComponentProps<typeof ImageCropperSelectionPrimitive> & { className?: ClassName };

function ImageCropperSelection({ "aria-label": ariaLabel, className, ...props }: ImageCropperSelectionProps) {
  const { cropArea } = useUiLabels();
  // White outline + black scrim sit on the photo, so they are theme-independent.
  return (
    <ImageCropperSelectionPrimitive
      aria-label={ariaLabel ?? cropArea}
      className={cn(
        "shadow-[0_0_0_9999px_rgb(0_0_0/0.5)] outline-2 -outline-offset-1 outline-white focus-visible:outline-ring data-[shape=circle]:rounded-full",
        className,
      )}
      {...props}
    />
  );
}

type ImageCropperHandleProps = ComponentProps<typeof ImageCropperHandlePrimitive> & { className?: ClassName };

/** Placed by its point on the selection's edge or corner, so it centers itself on that point. */
function ImageCropperHandle({ "aria-label": ariaLabel, className, ...props }: ImageCropperHandleProps) {
  const { cropHandle } = useUiLabels();
  return (
    <ImageCropperHandlePrimitive
      aria-label={ariaLabel ?? cropHandle(props.position)}
      className={cn(
        "size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-primary shadow-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-hidden",
        className,
      )}
      {...props}
    />
  );
}

type ImageCropperGridProps = ComponentProps<typeof ImageCropperGridPrimitive> & { className?: ClassName };

/** Rule-of-thirds lines, shown only while something is dragged. */
function ImageCropperGrid({ className, ...props }: ImageCropperGridProps) {
  return (
    <ImageCropperGridPrimitive
      className={cn(
        "crop-grid pointer-events-none opacity-0 transition-opacity data-[dragging]:opacity-100 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

type ImageCropperZoomProps = ComponentProps<typeof ImageCropperZoomPrimitive> & { className?: ClassName };

function ImageCropperZoom({ "aria-label": ariaLabel, className, ...props }: ImageCropperZoomProps) {
  const { cropZoom } = useUiLabels();
  return (
    <ImageCropperZoomPrimitive
      aria-label={ariaLabel ?? cropZoom}
      className={cn("w-full accent-primary data-[disabled]:opacity-50", className)}
      {...props}
    />
  );
}

type ImageCropperRotateProps = ComponentProps<typeof ImageCropperRotatePrimitive> & { className?: ClassName };

function ImageCropperRotate({ "aria-label": ariaLabel, className, children, ...props }: ImageCropperRotateProps) {
  const { cropRotate } = useUiLabels();
  return (
    <ImageCropperRotatePrimitive
      aria-label={ariaLabel ?? cropRotate}
      className={cn(buttonVariants({ variant: "outline", size: "icon" }), className)}
      {...props}
    >
      {children ?? <RotateCw aria-hidden="true" />}
    </ImageCropperRotatePrimitive>
  );
}

type ImageCropperFlipProps = ComponentProps<typeof ImageCropperFlipPrimitive> & { className?: ClassName };

function ImageCropperFlip({ "aria-label": ariaLabel, className, children, ...props }: ImageCropperFlipProps) {
  const { cropFlipHorizontal, cropFlipVertical } = useUiLabels();
  const vertical = props.direction === "vertical";
  return (
    <ImageCropperFlipPrimitive
      aria-label={ariaLabel ?? (vertical ? cropFlipVertical : cropFlipHorizontal)}
      className={cn(buttonVariants({ variant: "outline", size: "icon" }), className)}
      {...props}
    >
      {/* lucide names these by the centre line: a left-right mirror shows a vertical line. */}
      {children ?? (vertical ? <FlipHorizontal2 aria-hidden="true" /> : <FlipVertical2 aria-hidden="true" />)}
    </ImageCropperFlipPrimitive>
  );
}

export {
  ImageCropper,
  ImageCropperViewport,
  ImageCropperImage,
  ImageCropperSelection,
  ImageCropperHandle,
  ImageCropperGrid,
  ImageCropperZoom,
  ImageCropperRotate,
  ImageCropperFlip,
};
export type {
  ImageCropperProps,
  ImageCropperViewportProps,
  ImageCropperImageProps,
  ImageCropperSelectionProps,
  ImageCropperHandleProps,
  ImageCropperGridProps,
  ImageCropperZoomProps,
  ImageCropperRotateProps,
  ImageCropperFlipProps,
};
