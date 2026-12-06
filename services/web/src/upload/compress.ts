// Compression avant l'envoi (contrat T04 : 8 Mo maximum, "l'UI compresse avant l'envoi").
// Une photo de téléphone fait souvent 3 à 12 Mo en 4000 px. On la réduit à 2560 px de côté,
// assez pour détecter les visages du fond de la salle (T23), en JPEG.

export const MAX_UPLOAD_BYTES = 8 * 1024 * 1024;
export const ACCEPTED_TYPES = ['image/jpeg', 'image/png'];
const MAX_SIDE = 2560;
const KEEP_AS_IS_BYTES = 2 * 1024 * 1024; // en dessous de 2 Mo, on n'y touche pas
const QUALITIES = [0.85, 0.75, 0.6];

export interface PreparedPhoto {
  blob: Blob;
  name: string;
  compressed: boolean;
}

function toJpegName(name: string): string {
  return name.replace(/\.[^.]+$/, '') + '.jpg';
}

function canvasToBlob(canvas: HTMLCanvasElement, quality: number): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
}

/**
 * Renvoie la photo telle quelle si elle est petite, sinon une version réduite en JPEG.
 * Lève une erreur lisible si le fichier n'est pas une image JPEG/PNG ou reste trop lourd.
 */
export async function preparePhoto(file: File): Promise<PreparedPhoto> {
  if (!ACCEPTED_TYPES.includes(file.type)) {
    throw new Error('Format non accepté : choisissez une photo JPEG ou PNG.');
  }
  if (file.size <= KEEP_AS_IS_BYTES) return { blob: file, name: file.name, compressed: false };

  let bitmap: ImageBitmap;
  try {
    // imageOrientation : respecte la rotation EXIF des photos prises au téléphone
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    if (file.size <= MAX_UPLOAD_BYTES) return { blob: file, name: file.name, compressed: false };
    throw new Error('Impossible de lire cette image.');
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext('2d')?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();

  for (const quality of QUALITIES) {
    const blob = await canvasToBlob(canvas, quality);
    if (blob && blob.size <= MAX_UPLOAD_BYTES) {
      // Garder l'original s'il était déjà plus léger que la version recompressée
      if (blob.size >= file.size && file.size <= MAX_UPLOAD_BYTES) {
        return { blob: file, name: file.name, compressed: false };
      }
      return { blob, name: toJpegName(file.name), compressed: true };
    }
  }
  throw new Error('La photo reste au-dessus de 8 Mo même compressée.');
}
