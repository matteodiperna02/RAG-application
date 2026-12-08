# Docker: what it is and how this project uses it

This document explains what Docker does, why this project needs it, and how to start the Qdrant container from Docker Desktop or from the terminal. For the vector database itself, see [qdrant.md](qdrant.md). For the overall application design, see [architecture.md](../architecture.md).

---

## 1. What Docker is

Docker is a tool that **runs software in isolated boxes called containers**.

A container holds a program together with everything it needs to run (its libraries, its settings, its operating-system files). You don't install the program on your Mac: you download a ready-made package and Docker runs it for you.

| Feature | What it means |
|---|---|
| **No installation** | You run Qdrant without installing it on macOS. One command downloads and starts it. |
| **Same everywhere** | The container behaves the same on your Mac, on Windows and on a Linux server. |
| **Isolation** | The program sees only its own files and the ports and folders you give it. Deleting the container leaves your system clean. |
| **Start and stop** | One click (or one command) starts or stops it, without touching your Python code. |

### Why this project needs it

The RAG app stores PDF chunks as vectors in **Qdrant**, a vector database. Qdrant is a separate server program, not a Python library. The `qdrant-client` package installed with `uv` only *talks* to a Qdrant server; it does not contain one.

Docker is the simplest way to run that server on your own computer:

```
 Python code (qdrant-client)  ---- HTTP :6333 ---->  Qdrant server (inside a Docker container)
                                                     data saved in ./qdrant_storage on your Mac
```

---

## 2. Key concepts

| Concept | In this project |
|---|---|
| **Image** | A read-only package with a program inside, downloaded from Docker Hub. Here: `qdrant/qdrant`, the official Qdrant image. |
| **Container** | A running (or stopped) copy of an image. Here: the container named `qdrantRagDb`. You can create many containers from one image. |
| **Docker Hub** | The public registry Docker downloads images from (`hub.docker.com`). |
| **Pull** | Downloading an image to your computer (`docker pull qdrant/qdrant`). |
| **Port mapping** | Connects a port on your Mac to a port inside the container. `-p 6333:6333` means `localhost:6333` on your Mac reaches port `6333` in the container. |
| **Volume (bind mount)** | Connects a folder on your Mac to a folder inside the container. Files the container writes there stay on your Mac even if the container is deleted. |
| **Detached mode** | `-d`: the container runs in the background and gives your terminal back. |
| **Docker Desktop** | The Mac app that runs the Docker engine and gives you a UI to see and control images and containers. **It must be open** for any `docker` command to work. |

---

## 3. The container this project uses

The video (at 25:58) runs Qdrant with this command. Mac/Linux version:

```bash
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant
```

| Part | Purpose |
|---|---|
| `docker run` | Create a new container from an image and start it. If the image is not on your computer yet, it is pulled first. |
| `-d` | Detached: run in the background. The command only prints the new container's ID (a long hash). |
| `--name qdrantRagDb` | The container's name in Docker Desktop. Any name works; the video uses a similar one. Without it, Docker picks a random name. |
| `-p 6333:6333` | Port mapping `host:container`. `6333` is Qdrant's standard HTTP port, and the Python client connects to `http://localhost:6333`. |
| `-v "./qdrant_storage:/qdrant/storage"` | Volume `host_folder:container_folder`. Qdrant writes its data to `/qdrant/storage` inside the container; this maps it to the `qdrant_storage` folder in the project, so your vectors survive restarts and deletions of the container. |
| `qdrant/qdrant` | The image to run (the latest official Qdrant release). |

### Mac vs Windows

The video was recorded on Windows with PowerShell, where the volume is written as `"$(pwd)/qdrant_storage:/qdrant/storage"`. On Mac and Linux, use `./qdrant_storage` as above. If either form gives trouble, use the full absolute path, for example:

```bash
-v "/Users/<you>/Desktop/Projects/RAG-application/qdrant_storage:/qdrant/storage"
```

The storage folder does not need to be inside the project; it is only convenient.

---

## 4. Creating the container

Before either method: **open Docker Desktop** and wait until it says the engine is running (green status in the bottom-left corner).

Then create the storage folder in the project root:

```bash
mkdir -p qdrant_storage
```

### 4.1 Method A: from Docker Desktop (no terminal)

1. **Find the image.** Click the search bar at the top of Docker Desktop (or press `⌘K`) and type `qdrant/qdrant`. Pick the result published by **qdrant** (the official one).
2. **Pull it.** Click **Pull**. When it finishes, the image appears in the **Images** tab.
3. **Start a container from it.** In **Images**, click the **Run** button (▶) on the `qdrant/qdrant` row.
4. **Open the optional settings.** In the dialog, expand **Optional settings** and fill in:

   | Field | Value |
   |---|---|
   | Container name | `qdrantRagDb` |
   | Ports → Host port for `6333/tcp` | `6333` |
   | Ports → Host port for `6334/tcp` | leave empty (gRPC port, not used here) |
   | Volumes → Host path | click **…** and pick the `qdrant_storage` folder in the project |
   | Volumes → Container path | `/qdrant/storage` |

5. Click **Run**.

Docker Desktop opens the container's logs. After a few seconds you should see a line like `Qdrant HTTP listening on 6333`.

> If you leave the host port empty, Docker does not expose the port and Python cannot reach Qdrant. If you skip the volume, Qdrant keeps the data inside the container, and it is lost when the container is deleted.

### 4.2 Method B: from the terminal

From the project root:

```bash
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant
```

You get a long hash back and nothing else. The container now shows up in Docker Desktop → **Containers**, exactly as if you had created it with Method A. This is what the video does.

---

## 5. Checking that it works

| Check | Expected result |
|---|---|
| Docker Desktop → **Containers** | `qdrantRagDb` with status **Running** and port `6333:6333` |
| `docker ps` | One row with image `qdrant/qdrant` and name `qdrantRagDb` |
| `curl http://localhost:6333` | JSON with `"title":"qdrant - vector search engine"` and a version |
| Open http://localhost:6333/dashboard | Qdrant's web UI, with an empty **Collections** list |
| `ls qdrant_storage` | Folders such as `collections` and `aliases`, written by Qdrant |

---

## 6. Everyday commands

You create the container **once**. After that you only start and stop it.

| Task | Docker Desktop | Terminal |
|---|---|---|
| Start it again (e.g. after a reboot) | Containers → ▶ on `qdrantRagDb` | `docker start qdrantRagDb` |
| Stop it | Containers → ■ | `docker stop qdrantRagDb` |
| See its logs | Click the container name → **Logs** | `docker logs -f qdrantRagDb` |
| Delete the container (data in `qdrant_storage` stays) | Containers → 🗑 | `docker rm -f qdrantRagDb` |
| List containers, including stopped ones | Containers tab | `docker ps -a` |

Don't run `docker run` a second time with the same name: it fails with `Conflict. The container name "/qdrantRagDb" is already in use`. Use `docker start` instead.

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `zsh: command not found: docker` | The `docker` command is not on your PATH. Docker Desktop installs it in `~/.docker/bin`. | Open Docker Desktop once, then a new terminal. If it still fails, add `export PATH="$HOME/.docker/bin:$PATH"` to `~/.zshrc`, or in Docker Desktop → Settings → Advanced choose **System** for the CLI tools. |
| `Cannot connect to the Docker daemon` | Docker Desktop is not running. | Open Docker Desktop and wait for the engine to start. |
| `Conflict. The container name ... is already in use` | A container with that name already exists. | `docker start qdrantRagDb`, or delete it first with `docker rm -f qdrantRagDb`. |
| `Bind for 0.0.0.0:6333 failed: port is already allocated` | Another container or program is using port 6333. | Stop the other container in Docker Desktop, or map another host port (`-p 6335:6333`) and set `QDRANT_URL=http://localhost:6335` in `.env`. |
| Python raises a connection error on `localhost:6333` | The container is stopped, or it was created without the port mapping. | Start it; if `docker ps` shows no `6333` port, delete it and create it again with `-p 6333:6333`. |
| Data disappears after recreating the container | It was created without the volume. | Recreate it with `-v "./qdrant_storage:/qdrant/storage"`. |

---

## 8. Notes for this project

- `qdrant_storage/` is in `.gitignore`: it is database data, not source code, and it can grow large.
- The Qdrant URL comes from `QDRANT_URL` (default `http://localhost:6333`). If you map another host port, set it in `.env` ([configuration.md](../configuration.md)).
- In production you would not run Qdrant from your laptop. You would deploy the same image on a server or use Qdrant's managed cloud, and set `QDRANT_URL` (see [qdrant.md § 6](qdrant.md#6-how-the-rest-of-the-app-uses-it)).

---

## 9. References

- Docker Desktop for Mac: https://docs.docker.com/desktop/setup/install/mac-install/
- `docker run` reference: https://docs.docker.com/reference/cli/docker/container/run/
- Qdrant quickstart with Docker: https://qdrant.tech/documentation/quickstart/
- Reference video transcript, 25:06 to 28:05: [reference/transcription.md](../reference/transcription.md)
