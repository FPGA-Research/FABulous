"""Classes for generating and managing the geometry of FPGA fabrics."""

import csv
from pathlib import Path

from loguru import logger

from fabulous.fabric_definition.bel import Bel
from fabulous.fabric_definition.fabric import Fabric
from fabulous.fabric_definition.tile import Tile
from fabulous.geometry_generator.geometry_obj import Border, Location
from fabulous.geometry_generator.tile_geometry import TileGeometry

GENERATOR_VERSION = "1.0.0"


class FabricGeometry:
    """Fetch and hold geometric information about a fabric.

    Objects of this class can be constructed by passing a `Fabric` object
    and optionally, padding.

    Creates the fabric geometry by processing the given fabric definition
    and automatically generating the complete geometric layout.

    Parameters
    ----------
    fabric : Fabric
        The fabric object from CSV definition files
    padding : int
        Padding used throughout the geometry, by default 8

    Attributes
    ----------
    fabric : Fabric
        The fabric object passed from the CSV definition files
    tile_names : set[str]
        Set of unique tile_names in the fabric
    tile_geom_map : dict[str, TileGeometry]
        Map of the geometry of each tile by name
    tile_locs : list[list[Location | None]]
        Locations of all tiles in the fabric
    padding : int
        Padding used throughout the geometry, in multiples of the width between wires
    width : int
        Width of the fabric
    height : int
        Height of the fabric
    """

    fabric: Fabric
    tile_names: set[str]
    tile_geom_map: dict[str, TileGeometry]
    tile_locs: list[list[Location | None]]
    padding: int
    width: int
    height: int

    def __init__(self, fabric: Fabric, padding: int = 8) -> None:
        self.fabric = fabric
        self.tile_names = set()
        self.tile_geom_map = {}
        self.tile_locs = []
        self.padding = padding
        self.width = 0
        self.height = 0

        self.generate_geometry()

    def gen_neighbour_constraints(
        self, queried: TileGeometry, wired_tile_names: set[str]
    ) -> None:
        """Link the wire constraints of a tile's neighbour once they exist.

        A neighbour whose wires are not yet generated is not linked, so the
        queried tile lays out its wires freely and the neighbour aligns to it.

        Parameters
        ----------
        queried : TileGeometry
            The tile geometry to generate constraints for
        wired_tile_names : set[str]
            Names of the tiles whose wires are already generated
        """
        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]
                if tile is None:
                    continue
                tile_name = tile.name
                tile_geom = self.tile_geom_map[tile_name]

                if tile_geom is queried:
                    searched_tile = None
                    # Pick the in-fabric neighbour on the relevant axis:
                    # for NORTHSOUTH borders that means the tile above or
                    # below (whichever is non-NULL); for EASTWEST it's the
                    # tile to the left or right. T-shaped fabrics can have
                    # one side be NULL even when i / j is not at the grid
                    # bounds, so we fall back to the opposite direction.
                    if queried.border == Border.NORTHSOUTH:
                        if i + 1 < self.fabric.number_of_rows:
                            searched_tile = self.fabric.tile[i + 1][j]
                        if searched_tile is None and i - 1 >= 0:
                            searched_tile = self.fabric.tile[i - 1][j]

                    elif queried.border == Border.EASTWEST:
                        if j + 1 < self.fabric.number_of_columns:
                            searched_tile = self.fabric.tile[i][j + 1]
                        if searched_tile is None and j - 1 >= 0:
                            searched_tile = self.fabric.tile[i][j - 1]

                    if (
                        searched_tile is not None
                        and searched_tile.name in wired_tile_names
                    ):
                        searched_tile_name = searched_tile.name
                        queried.neighbour_constraints = self.tile_geom_map[
                            searched_tile_name
                        ].wire_constraints
                        queried.neighbour_name = searched_tile_name

    def generate_geometry(self) -> None:
        """Generate the geometric information from the given fabric object.

        The border attribute is set for tiles that are located at a border of the tile.
        This is done to ensure no stair-like wires being generated for these tiles. The
        distinction left/right and top/bottom is made, to prevent generation of
        horizontal and vertical stair-like wires respectively.

        Raises
        ------
        TypeError
            If the tile grid yielded a name that belongs to a supertile.
        RuntimeError
            If a tile's switch matrix position was not adjusted.
        """
        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None:
                    self.tile_names.add(tile.name)

                    if tile.name not in self.tile_geom_map:
                        self.tile_geom_map[tile.name] = TileGeometry()

                    tile_geom = self.tile_geom_map[tile.name]
                    # A tile sits on a north/south border if it is on the
                    # top/bottom row OR the cell above/below is NULL — the
                    # latter case lets termination tiles on the inner edge
                    # of T-shaped fabrics be classified correctly.
                    north_south = (
                        i == 0
                        or i + 1 == self.fabric.number_of_rows
                        or self.fabric.tile[i - 1][j] is None
                        or self.fabric.tile[i + 1][j] is None
                    )
                    east_west = (
                        j == 0
                        or j + 1 == self.fabric.number_of_columns
                        or self.fabric.tile[i][j - 1] is None
                        or self.fabric.tile[i][j + 1] is None
                    )

                    if north_south and east_west:
                        tile_geom.border = Border.CORNER
                    elif north_south:
                        tile_geom.border = Border.NORTHSOUTH
                    elif east_west:
                        tile_geom.border = Border.EASTWEST

        # generate geometry for central tiles first
        # to avoid conflicts at outer tiles:
        # with the geometry of inner tiles already
        # generated, outer tiles can simply generate
        # their wires such that everything lines up.
        inner_tile_names = []
        outer_tile_names = []

        for tile_name in self.tile_names:
            tile_geom = self.tile_geom_map[tile_name]
            if tile_geom.border == Border.NONE:
                inner_tile_names.append(tile_name)
            else:
                outer_tile_names.append(tile_name)

        # A supertile-level BEL is drawn in the supertile's master tile, so map
        # each master tile name to the supertile BELs it hosts.
        master_bels: dict[str, list[Bel]] = {}
        for super_tile in self.fabric.super_tile_dic.values():
            mx, my = super_tile.get_master_tile_coords()
            master_tile = super_tile.tile_at(mx, my)
            master_bels.setdefault(master_tile.name, []).extend(super_tile.bels)

        for tile_name in self.tile_names:
            named_tile = self.fabric.get_tile_by_name(tile_name)
            if not isinstance(named_tile, Tile):
                raise TypeError(f"{tile_name!r} is a supertile, not a tile.")
            tile_geom = self.tile_geom_map[tile_name]
            tile_geom.generate_geometry(
                named_tile, self.padding, extra_bels=master_bels.get(tile_name, [])
            )

        # This step is for figuring out, which tile
        # is the widest/tallest in each column/row
        # All tiles are resized to those dimensions
        # in order to form a regular grid.
        tile_geometries: list[list[TileGeometry]] = []
        for i in range(self.fabric.number_of_rows):
            tile_geometries.append([])
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is None:
                    tile_geometries[i].append(TileGeometry())
                else:
                    tile_geometries[i].append(self.tile_geom_map[tile.name])

        max_widths = []
        max_sm_rel_x_values = []
        max_sm_widths = []
        for j in range(self.fabric.number_of_columns):
            max_width = 0
            max_sm_rel_x = 0
            max_sm_width = 0
            for i in range(self.fabric.number_of_rows):
                max_width = max(max_width, tile_geometries[i][j].width)
                max_sm_rel_x = max(
                    max_sm_rel_x, tile_geometries[i][j].sm_geometry.rel_x
                )
                max_sm_width = max(
                    max_sm_width, tile_geometries[i][j].sm_geometry.width
                )
            max_widths.append(max_width)
            max_sm_rel_x_values.append(max_sm_rel_x)
            max_sm_widths.append(max_sm_width)

        lowest_sm_y_coords = []
        max_heights = []
        for i in range(self.fabric.number_of_rows):
            lowest_sm_y_coord = 0
            max_height = 0
            for j in range(self.fabric.number_of_columns):
                sm_rel_y = tile_geometries[i][j].sm_geometry.rel_y
                sm_height = tile_geometries[i][j].sm_geometry.height
                lowest_sm_y_coord = max(lowest_sm_y_coord, sm_rel_y + sm_height)
                max_height = max(max_height, tile_geometries[i][j].height)
            lowest_sm_y_coords.append(lowest_sm_y_coord)
            max_heights.append(max_height)

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None:
                    max_width_in_column = max_widths[j]
                    max_sm_width_in_column = max_sm_widths[j]
                    max_sm_rel_x_in_column = max_sm_rel_x_values[j]
                    max_height_in_row = max_heights[i]
                    tile_geom = self.tile_geom_map[tile.name]

                    tile_geom.adjust_dimensions(
                        max_width_in_column,
                        max_height_in_row,
                        max_sm_width_in_column,
                        max_sm_rel_x_in_column,
                    )

        for i in range(self.fabric.number_of_rows):
            self.tile_locs.append([])
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]
                if tile is None:
                    self.tile_locs[i].append(None)
                else:
                    tile_x = sum([max_widths[k] for k in range(j)])
                    tile_y = sum([max_heights[k] for k in range(i)])
                    self.tile_locs[i].append(Location(tile_x, tile_y))

        # this step is for figuring out the fabric dimensions
        # as tile dimensions are fixed by now.
        # Because of the top left point of the fabric being
        # the origin (0, 0), the fabrics dimensions can be
        # figured out by determining the rightmost and
        # bottommost points of the fabric.
        right_most_x = 0
        bottom_most_y = 0
        for i in range(self.fabric.number_of_rows):
            tile = self.fabric.tile[i][-1]
            tile_loc = self.tile_locs[i][-1]
            if tile is not None and tile_loc is not None:
                tile_geom = self.tile_geom_map[tile.name]
                tile_rightmost_x = tile_loc.x + tile_geom.width
                right_most_x = max(right_most_x, tile_rightmost_x)

        for j in range(self.fabric.number_of_columns):
            tile = self.fabric.tile[-1][j]
            tile_loc = self.tile_locs[-1][j]
            if tile is not None and tile_loc is not None:
                tile_geom = self.tile_geom_map[tile.name]
                tile_bottommost_y = tile_loc.y + tile_geom.height
                bottom_most_y = max(bottom_most_y, tile_bottommost_y)

        self.width = right_most_x
        self.height = bottom_most_y

        # this step is for rearranging the switch matrices by setting
        # the relX/relY appropriately. This is done to ensure that
        # all inter-tile wires line up correctly.
        adjusted_tile_names = set()

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None and tile.name not in adjusted_tile_names:
                    lowest_sm_y_in_row = lowest_sm_y_coords[i]
                    tile_geom = self.tile_geom_map[tile.name]
                    tile_geom.adjust_sm_pos(lowest_sm_y_in_row, self.padding)
                    adjusted_tile_names.add(tile.name)

        if adjusted_tile_names != self.tile_names:
            raise RuntimeError(
                "Switch matrix position not adjusted for tiles: "
                f"{sorted(self.tile_names - adjusted_tile_names)}"
            )

        # By now, the geometry of the whole fabric is fixed,
        # hence we can start generating the inter-tile wires.
        for tile_name in inner_tile_names:
            tile_geom = self.tile_geom_map[tile_name]
            tile_geom.generate_wires(self.padding)

        wired_tile_names = set(inner_tile_names)
        for tile_name in outer_tile_names:
            tile_geom = self.tile_geom_map[tile_name]
            self.gen_neighbour_constraints(tile_geom, wired_tile_names)
            tile_geom.generate_wires(self.padding)
            wired_tile_names.add(tile_name)

    def total_wire_lines(self) -> int:
        """Return the total amount of lines (segments) of wires of the fabrics routing.

        Can, for instance, be used to initialize the size of datastructures in the
        frontend.
        """
        line_geom_map = {}
        total_wire_lines = 0

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]
                if tile is None:
                    continue

                if tile.name not in line_geom_map:
                    tile_geom = self.tile_geom_map[tile.name]
                    tile_lines = tile_geom.total_wire_lines()
                    line_geom_map[tile.name] = tile_lines
                    total_wire_lines += tile_lines
                else:
                    total_wire_lines += line_geom_map[tile.name]

        return total_wire_lines

    def save_to_csv(self, file_name: Path) -> None:
        """Save geometric information of the given fabric for the graphical frontend.

        Parameters
        ----------
        file_name : Path
            The path of the csv file
        """
        logger.info(
            f"Generating geometry csv file for {self.fabric.name} # file name: "
            f"{file_name}"
        )

        with file_name.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file, lineterminator="\n")

            writer.writerows(
                [
                    ["PARAMS"],
                    ["GeneratorVersion"] + [GENERATOR_VERSION],
                    ["Name"] + [self.fabric.name],
                    ["Rows"] + [str(self.fabric.number_of_rows)],
                    ["Columns"] + [str(self.fabric.number_of_columns)],
                    ["Width"] + [str(self.width)],
                    ["Height"] + [str(self.height)],
                    ["Lines"] + [str(self.total_wire_lines())],
                    [],
                ]
            )

            writer.writerow(["FABRIC_DEF"])
            for i in range(self.fabric.number_of_rows):
                writer.writerow(
                    [
                        tile.name if tile is not None else "Null"
                        for tile in self.fabric.tile[i]
                    ]
                )
            writer.writerow([])

            writer.writerow(["FABRIC_LOCS"])
            for i in range(self.fabric.number_of_rows):
                writer.writerow(
                    [loc if loc is not None else "Null" for loc in self.tile_locs[i]]
                )
            writer.writerows([[], []])

            for tile_name in sorted(self.tile_names):
                tile_geometry = self.tile_geom_map[tile_name]
                tile_geometry.save_to_csv(writer)

    def __repr__(self) -> str:
        """Return the string representation of the fabric geometry.

        Provides a formatted view of the tile dimensions and locations in a
        grid layout showing the fabric structure.

        Returns
        -------
        str
            Multi-line string showing tile dimensions and locations
        """
        geometry = "Respective dimensions of tiles: \n"
        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is None:
                    geometry += "Null".ljust(8) + "\t"
                else:
                    geometry += f"{str(self.tile_geom_map[tile.name]).ljust(8)}\t "
            geometry += "\n"
        geometry += "Respective locations of tiles: \n"

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                loc = self.tile_locs[i][j]
                if loc is None:
                    geometry += "Null".ljust(8) + "\t"
                else:
                    geometry += f"{str(loc).ljust(8)}\t "
            geometry += "\n"
        return geometry
