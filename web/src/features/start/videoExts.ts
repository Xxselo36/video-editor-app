/** The extensions of the video files an upload takes (backend/uploads.py
 *  VIDEO_EXTS and more; also how the Vorschau tells a file name's
 *  extension from a title's dots). A pick or drop of a file the browser
 *  doesn't type as a video goes by these (./videoPicker pickedKind): one
 *  missing here would refuse a real video. The server goes by what is in
 *  the file (src/ffmpeg_utils.py UPLOAD_FORMATS has a format for each), so
 *  camera and broadcast formats browsers type oddly or not at all are here
 *  too (MXF is application/mxf; VOB, DV, TOD, INSV …).
 *  A module of its own: the lists of projects need no picker. */
export const VIDEO_EXTS = [
  "mov", "qt", "mp4", "m4v", "hevc", "h265", "265", "3gp", "3g2", "webm", "mkv", "avi", "mts", "m2ts", "m2t", "ts", "tod",
  "mod", "mpg", "mpeg", "m2v", "vob", "wmv", "asf", "flv", "f4v", "ogv", "dv", "mxf", "divx", "insv", "lrv",
] as const;
export const VIDEO_EXT = new RegExp(`\\.(${VIDEO_EXTS.join("|")})$`, "i");
