"""List active maps without using Pist's personal record or spreadsheet application."""

import argparse
from pathlib import Path

from berries import CampaignCatalog


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('game_dir', type=Path)
    args = parser.parse_args()

    catalog = CampaignCatalog.from_game_dir(args.game_dir)
    for campaign in catalog.campaigns:
        print(campaign.directory)
        for level, side in campaign.iter_sides():
            print(f'  {side.name}: {level.sid} -> {level[side].file_path}')


if __name__ == '__main__':
    main()
