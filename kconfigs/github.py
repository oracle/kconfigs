# Copyright (c) 2024, Oracle and/or/ its affiliates.
# Licensed under the terms of the GNU General Public License.
import json
import os
import re
import urllib.parse
from itertools import count
from pathlib import Path
from typing import Mapping
from typing import NamedTuple
from typing import TypedDict
from typing import cast

from kconfigs.distro import DistroConfig
from kconfigs.index import Index
from kconfigs.index import IndexId
from kconfigs.index import alru_cache
from kconfigs.model import JSON
from kconfigs.model import Artifact
from kconfigs.model import IndexState
from kconfigs.util import download_file_mem


class GithubIndexId(NamedTuple):
    owner: str
    repo: str
    tag_pattern: str

    def __str__(self) -> str:
        return f"github-{self.owner}-{self.repo}:{self.tag_pattern}"


class GithubIndexStateData(TypedDict):
    tag_name: str
    tarball_url: str


def github_data(state: IndexState) -> GithubIndexStateData:
    return cast(GithubIndexStateData, state.data)


def _repo_parts(index: str) -> tuple[str, str]:
    owner, repo = urllib.parse.urlparse(index).path.strip("/").split("/")
    return owner, repo


async def _query_latest_tag(index_id: GithubIndexId) -> GithubIndexStateData:
    owner, repo, tag_pattern = index_id
    pattern = re.compile(tag_pattern)
    url = f"https://api.github.com/repos/{owner}/{repo}/tags"
    token = os.getenv("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    per_page = 100
    for page in count(1):
        data = await download_file_mem(
            f"{url}?per_page={per_page}&page={page}", headers=headers
        )
        tags = json.loads(data)
        for tag in tags:
            if pattern.fullmatch(tag["name"]):
                return {
                    "tag_name": tag["name"],
                    "tarball_url": tag["tarball_url"],
                }
        if len(tags) < per_page:
            break
    raise ValueError(f"No tag in {owner}/{repo} matches {tag_pattern!r}")


class GithubIndex(Index):
    def __init__(self, index_id: IndexId, path: Path):
        super().__init__(index_id, path)
        if not isinstance(index_id, GithubIndexId):
            raise TypeError(
                f"{type(self).__name__} requires GithubIndexId, "
                f"not {type(index_id).__name__}"
            )
        self.github_id = index_id

    @classmethod
    def index_id(cls, dc: DistroConfig) -> GithubIndexId:
        if dc.tag_pattern is None:
            raise ValueError(f"{dc.name} requires a GitHub tag_pattern")
        return GithubIndexId(*_repo_parts(dc.index), dc.tag_pattern)

    @alru_cache
    async def check(self) -> IndexState:
        data = await _query_latest_tag(self.github_id)
        return IndexState(
            self.name, str(self.id), cast(Mapping[str, JSON], data)
        )

    async def resolve(self, dc: DistroConfig) -> Artifact:
        if self.index_id(dc) != self.id:
            raise ValueError(
                f"{type(self).__name__}.resolve() got distro for "
                f"{self.index_id(dc)}, expected {self.id}"
            )
        state = await self.check()
        data = github_data(state)
        return Artifact(
            url=data["tarball_url"],
            checksum=None,
            signature_url=None,
            source_index_state=state,
            version=data["tag_name"],
        )
