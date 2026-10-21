/**
 * Motor de Compresión Edge en Cliente (<canvas> + browser-image-compression) (Fase 3).
 *
 * Procesa cualquier fotografía capturada desde la cámara trasera (`capture="environment"`)
 * antes de guardarla en IndexedDB (`sync_queue`) o transmitirla al backend:
 * 1. Redimensiona preservando relación de aspecto (máx. 1600px).
 * 2. Convierte a formato `image/webp` mediante el elemento `<canvas>`.
 * 3. Ajusta iterativamente la calidad para garantizar un peso estrictamente < 500KB.
 * 4. Calcula el hash SHA-256 en el navegador vía Web Crypto API.
 */

import imageCompression from "browser-image-compression";

const MAX_EDGE_BYTES = 500 * 1024; // 500 KB estricto
const MAX_DIMENSION_PX = 1600;

export interface EdgeCompressedImage {
  webpBlob: Blob;
  webpFile: File;
  originalSizeBytes: number;
  compressedSizeBytes: number;
  sha256Hex: string;
  width: number;
  height: number;
  previewDataUrl: string;
}

/**
 * Calcula el hash SHA-256 en formato hexadecimal de un Blob binario usando Web Crypto API.
 */
async function computeBlobSha256(blob: Blob): Promise<string> {
  const arrayBuffer = await blob.arrayBuffer();
  if (typeof crypto !== "undefined" && crypto.subtle) {
    const hashBuffer = await crypto.subtle.digest("SHA-256", arrayBuffer);
    const hashArray = Array.from(new Uint8Array(hashBuffer));
    return hashArray.map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  return "sha256-unavailable-in-insecure-context";
}

/**
 * Convierte un Blob a Data URL para previsualización instantánea en el formulario.
 */
function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      if (typeof reader.result === "string") {
        resolve(reader.result);
      } else {
        reject(new Error("No se pudo generar la vista previa de la imagen."));
      }
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

/**
 * Carga un objeto File en un elemento HTMLImageElement para dibujo en `<canvas>`.
 */
function loadImageElement(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(objectUrl);
      resolve(img);
    };
    img.onerror = (err) => {
      URL.revokeObjectURL(objectUrl);
      reject(err);
    };
    img.src = objectUrl;
  });
}

/**
 * Exporta el contenido de un `<canvas>` como Blob `image/webp` con la calidad indicada.
 */
function canvasToWebpBlob(
  canvas: HTMLCanvasElement,
  quality: number
): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          reject(new Error("El navegador no pudo codificar el canvas a WebP."));
          return;
        }
        resolve(blob);
      },
      "image/webp",
      quality
    );
  });
}

/**
 * Comprime la evidencia fotográfica en el Edge a formato WebP y menos de 500KB.
 */
export async function compressEvidenceToWebpEdge(
  sourceFile: File
): Promise<EdgeCompressedImage> {
  const originalSizeBytes = sourceFile.size;

  const img = await loadImageElement(sourceFile);
  let targetWidth = img.naturalWidth || img.width;
  let targetHeight = img.naturalHeight || img.height;

  if (targetWidth > MAX_DIMENSION_PX || targetHeight > MAX_DIMENSION_PX) {
    const scale = Math.min(
      MAX_DIMENSION_PX / targetWidth,
      MAX_DIMENSION_PX / targetHeight
    );
    targetWidth = Math.max(1, Math.round(targetWidth * scale));
    targetHeight = Math.max(1, Math.round(targetHeight * scale));
  }

  const canvas = document.createElement("canvas");
  canvas.width = targetWidth;
  canvas.height = targetHeight;

  const ctx = canvas.getContext("2d");
  if (!ctx) {
    throw new Error("Contexto 2D de <canvas> no disponible en este dispositivo.");
  }

  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, 0, 0, targetWidth, targetHeight);

  // Búsqueda iterativa de calidad WebP en <canvas> para garantizar < 500KB
  const qualitySteps = [0.82, 0.72, 0.62, 0.5, 0.4, 0.3];
  let bestBlob: Blob | null = null;

  for (const quality of qualitySteps) {
    const candidate = await canvasToWebpBlob(canvas, quality);
    bestBlob = candidate;
    if (candidate.size < MAX_EDGE_BYTES) {
      break;
    }
  }

  // Si aún supera 500KB (imágenes de altísima entropía), aplicamos browser-image-compression
  if (!bestBlob || bestBlob.size >= MAX_EDGE_BYTES) {
    const fallbackFile = await imageCompression(sourceFile, {
      maxSizeMB: 0.46,
      maxWidthOrHeight: 1280,
      useWebWorker: true,
      fileType: "image/webp",
      initialQuality: 0.7,
    });
    bestBlob = new Blob([await fallbackFile.arrayBuffer()], {
      type: "image/webp",
    });
  }

  const webpFile = new File([bestBlob], `evidence-${Date.now()}.webp`, {
    type: "image/webp",
    lastModified: Date.now(),
  });

  const [sha256Hex, previewDataUrl] = await Promise.all([
    computeBlobSha256(bestBlob),
    blobToDataUrl(bestBlob),
  ]);

  return {
    webpBlob: bestBlob,
    webpFile,
    originalSizeBytes,
    compressedSizeBytes: bestBlob.size,
    sha256Hex,
    width: targetWidth,
    height: targetHeight,
    previewDataUrl,
  };
}
