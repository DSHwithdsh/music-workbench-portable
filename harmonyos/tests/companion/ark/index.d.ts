// Only two strictly validated local names can be used, relative to an authorized directory FD.
export const openNew: (dir: number, path: string, id: string, part: boolean, size: number) => number;
export const verify: (dir: number, path: string, id: string, part: boolean, size: number, fd: number) => void;
export const rewind: (dir: number, path: string, id: string, part: boolean, size: number, fd: number) => void;
export const discard: (dir: number, path: string, id: string, part: boolean, size: number, fd: number) => void;
