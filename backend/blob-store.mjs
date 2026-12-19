import { readFileSync } from 'node:fs';
import { BlobPreconditionFailedError, get, put } from '@vercel/blob';

const { operation, path, data, contentType, etag } = JSON.parse(readFileSync(0, 'utf8'));

try {
  let output;
  switch (operation) {
    case 'read': {
      const result = await get(path, { access: 'private', useCache: false });
      output = result ? {
        data: Buffer.from(await new Response(result.stream).arrayBuffer()).toString('base64'),
        etag: result.blob.etag
      } : { missing: true };
      break;
    }
    case 'write': {
      const result = await put(path, Buffer.from(data, 'base64'), {
        access: 'private',
        addRandomSuffix: false,
        contentType,
        allowOverwrite: Boolean(etag),
        ...(etag ? { ifMatch: etag } : {})
      });
      output = { etag: result.etag };
      break;
    }
    default:
      throw new Error('Invalid storage operation');
  }
  process.stdout.write(JSON.stringify(output));
} catch (error) {
  const conflict = (
    error instanceof BlobPreconditionFailedError ||
    (operation === 'write' && !etag && /already exists|allowOverwrite/i.test(error.message))
  );
  process.stdout.write(JSON.stringify(conflict ? { conflict: true } : { error: error.name }));
}
