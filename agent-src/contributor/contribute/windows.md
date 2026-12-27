# Windows and file names

- Ask whether a folder can be read by opening it with `os.scandir`, not with `os.access`, which says yes to a closed folder on Windows. <!-- lesson:c643c8 -->
- Compare upper and lower case of file names on the names as they are written, before `resolve()`. <!-- lesson:bf678f -->
