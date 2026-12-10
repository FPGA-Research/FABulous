"""Classes for generating and managing the geometry of FPGA fabrics."""

from csv import writer as csvWriter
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
    tileNames : set[str]
        Set of unique tileNames in the fabric
    tile_geom_map : dict[str, TileGeometry]
        Map of the geometry of each tile by name
    tileLocs : list[list[Location | None]]
        Locations of all tiles in the fabric
    padding : int
        Padding used throughout the geometry, in multiples of the width between wires
    width : int
        Width of the fabric
    height : int
        Height of the fabric
    """

    fabric: Fabric
    tileNames: set[str]
    tile_geom_map: dict[str, TileGeometry]
    tileLocs: list[list[Location | None]]
    padding: int
    width: int
    height: int

    def __init__(self, fabric: Fabric, padding: int = 8) -> None:
        self.fabric = fabric
        self.tileNames = set()
        self.tile_geom_map = {}
        self.tileLocs = []
        self.padding = padding
        self.width = 0
        self.height = 0

        self.generateGeometry()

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
                tileName = tile.name
                tileGeom = self.tile_geom_map[tileName]

                if tileGeom is queried:
                    searchedTile = None
                    # Pick the in-fabric neighbour on the relevant axis:
                    # for NORTHSOUTH borders that means the tile above or
                    # below (whichever is non-NULL); for EASTWEST it's the
                    # tile to the left or right. T-shaped fabrics can have
                    # one side be NULL even when i / j is not at the grid
                    # bounds, so we fall back to the opposite direction.
                    if queried.border == Border.NORTHSOUTH:
                        if i + 1 < self.fabric.number_of_rows:
                            searchedTile = self.fabric.tile[i + 1][j]
                        if searchedTile is None and i - 1 >= 0:
                            searchedTile = self.fabric.tile[i - 1][j]

                    elif queried.border == Border.EASTWEST:
                        if j + 1 < self.fabric.number_of_columns:
                            searchedTile = self.fabric.tile[i][j + 1]
                        if searchedTile is None and j - 1 >= 0:
                            searchedTile = self.fabric.tile[i][j - 1]

                    if (
                        searchedTile is not None
                        and searchedTile.name in wired_tile_names
                    ):
                        searchedTileName = searchedTile.name
                        queried.neighbourConstraints = self.tile_geom_map[
                            searchedTileName
                        ].wireConstraints
                        queried.neighbour_name = searchedTileName

    def generateGeometry(self) -> None:
        """Generate the geometric information from the given fabric object.

        The border attribute is set for tiles that are located at a border of the tile.
        This is done to ensure no stair-like wires being generated for these tiles. The
        distinction left/right and top/bottom is made, to prevent generation of
        horizontal and vertical stair-like wires respectively.

        Raises
        ------
        TypeError
            If the tile grid yielded a name that belongs to a supertile.
        """
        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None:
                    self.tileNames.add(tile.name)

                    if tile.name not in self.tile_geom_map:
                        self.tile_geom_map[tile.name] = TileGeometry()

                    tileGeom = self.tile_geom_map[tile.name]
                    # A tile sits on a north/south border if it is on the
                    # top/bottom row OR the cell above/below is NULL — the
                    # latter case lets termination tiles on the inner edge
                    # of T-shaped fabrics be classified correctly.
                    northSouth = (
                        i == 0
                        or i + 1 == self.fabric.number_of_rows
                        or self.fabric.tile[i - 1][j] is None
                        or self.fabric.tile[i + 1][j] is None
                    )
                    eastWest = (
                        j == 0
                        or j + 1 == self.fabric.number_of_columns
                        or self.fabric.tile[i][j - 1] is None
                        or self.fabric.tile[i][j + 1] is None
                    )

                    if northSouth and eastWest:
                        tileGeom.border = Border.CORNER
                    elif northSouth:
                        tileGeom.border = Border.NORTHSOUTH
                    elif eastWest:
                        tileGeom.border = Border.EASTWEST

        # generate geometry for central tiles first
        # to avoid conflicts at outer tiles:
        # with the geometry of inner tiles already
        # generated, outer tiles can simply generate
        # their wires such that everything lines up.
        innerTileNames = []
        outerTileNames = []

        for tileName in self.tileNames:
            tileGeom = self.tile_geom_map[tileName]
            if tileGeom.border == Border.NONE:
                innerTileNames.append(tileName)
            else:
                outerTileNames.append(tileName)

        # A supertile-level BEL is drawn in the supertile's master tile, so map
        # each master tile name to the supertile BELs it hosts.
        master_bels: dict[str, list[Bel]] = {}
        for superTile in self.fabric.super_tile_dic.values():
            mx, my = superTile.get_master_tile_coords()
            master_tile = superTile.tile_at(mx, my)
            master_bels.setdefault(master_tile.name, []).extend(superTile.bels)

        for tileName in self.tileNames:
            named_tile = self.fabric.get_tile_by_name(tileName)
            if not isinstance(named_tile, Tile):
                raise TypeError(f"{tileName!r} is a supertile, not a tile.")
            tileGeom = self.tile_geom_map[tileName]
            tileGeom.generateGeometry(
                named_tile, self.padding, extra_bels=master_bels.get(tileName, [])
            )

        # This step is for figuring out, which tile
        # is the widest/tallest in each column/row
        # All tiles are resized to those dimensions
        # in order to form a regular grid.
        tileGeometries: list[list[TileGeometry]] = []
        for i in range(self.fabric.number_of_rows):
            tileGeometries.append([])
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is None:
                    tileGeometries[i].append(TileGeometry())
                else:
                    tileGeometries[i].append(self.tile_geom_map[tile.name])

        maxWidths = []
        maxSmRelXValues = []
        maxSmWidths = []
        for j in range(self.fabric.number_of_columns):
            maxWidth = 0
            maxSmRelX = 0
            maxSmWidth = 0
            for i in range(self.fabric.number_of_rows):
                maxWidth = max(maxWidth, tileGeometries[i][j].width)
                maxSmRelX = max(maxSmRelX, tileGeometries[i][j].smGeometry.relX)
                maxSmWidth = max(maxSmWidth, tileGeometries[i][j].smGeometry.width)
            maxWidths.append(maxWidth)
            maxSmRelXValues.append(maxSmRelX)
            maxSmWidths.append(maxSmWidth)

        lowestSmYCoords = []
        maxHeights = []
        for i in range(self.fabric.number_of_rows):
            lowestSmYCoord = 0
            maxHeight = 0
            for j in range(self.fabric.number_of_columns):
                smRelY = tileGeometries[i][j].smGeometry.relY
                smHeight = tileGeometries[i][j].smGeometry.height
                lowestSmYCoord = max(lowestSmYCoord, smRelY + smHeight)
                maxHeight = max(maxHeight, tileGeometries[i][j].height)
            lowestSmYCoords.append(lowestSmYCoord)
            maxHeights.append(maxHeight)

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None:
                    maxWidthInColumn = maxWidths[j]
                    maxSmWidthInColumn = maxSmWidths[j]
                    maxSmRelXInColumn = maxSmRelXValues[j]
                    maxHeightInRow = maxHeights[i]
                    tileGeom = self.tile_geom_map[tile.name]

                    tileGeom.adjust_dimensions(
                        maxWidthInColumn,
                        maxHeightInRow,
                        maxSmWidthInColumn,
                        maxSmRelXInColumn,
                    )

        for i in range(self.fabric.number_of_rows):
            self.tileLocs.append([])
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]
                if tile is None:
                    self.tileLocs[i].append(None)
                else:
                    tileX = sum([maxWidths[k] for k in range(j)])
                    tileY = sum([maxHeights[k] for k in range(i)])
                    self.tileLocs[i].append(Location(tileX, tileY))

        # this step is for figuring out the fabric dimensions
        # as tile dimensions are fixed by now.
        # Because of the top left point of the fabric being
        # the origin (0, 0), the fabrics dimensions can be
        # figured out by determining the rightmost and
        # bottommost points of the fabric.
        rightMostX = 0
        bottomMostY = 0
        for i in range(self.fabric.number_of_rows):
            tile = self.fabric.tile[i][-1]
            tileLoc = self.tileLocs[i][-1]
            if tile is not None and tileLoc is not None:
                tileGeom = self.tile_geom_map[tile.name]
                tileRightmostX = tileLoc.x + tileGeom.width
                rightMostX = max(rightMostX, tileRightmostX)

        for j in range(self.fabric.number_of_columns):
            tile = self.fabric.tile[-1][j]
            tileLoc = self.tileLocs[-1][j]
            if tile is not None and tileLoc is not None:
                tileGeom = self.tile_geom_map[tile.name]
                tileBottommostY = tileLoc.y + tileGeom.height
                bottomMostY = max(bottomMostY, tileBottommostY)

        self.width = rightMostX
        self.height = bottomMostY

        # this step is for rearranging the switch matrices by setting
        # the relX/relY appropriately. This is done to ensure that
        # all inter-tile wires line up correctly.
        adjustedTileNames = set()

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]

                if tile is not None and tile.name not in adjustedTileNames:
                    lowestSmYInRow = lowestSmYCoords[i]
                    tileGeom = self.tile_geom_map[tile.name]
                    tileGeom.adjustSmPos(lowestSmYInRow, self.padding)
                    adjustedTileNames.add(tile.name)

        # all tiles should now be adjusted
        assert adjustedTileNames == self.tileNames

        # By now, the geometry of the whole fabric is fixed,
        # hence we can start generating the inter-tile wires.
        for tileName in innerTileNames:
            tileGeom = self.tile_geom_map[tileName]
            tileGeom.generate_wires(self.padding)

        wired_tile_names = set(innerTileNames)
        for tileName in outerTileNames:
            tileGeom = self.tile_geom_map[tileName]
            self.gen_neighbour_constraints(tileGeom, wired_tile_names)
            tileGeom.generate_wires(self.padding)
            wired_tile_names.add(tileName)

    def totalWireLines(self) -> int:
        """Return the total amount of lines (segments) of wires of the fabrics routing.

        Can, for instance, be used to initialize the size of datastructures in the
        frontend.
        """
        lineGeomMap = {}
        totalWireLines = 0

        for i in range(self.fabric.number_of_rows):
            for j in range(self.fabric.number_of_columns):
                tile = self.fabric.tile[i][j]
                if tile is None:
                    continue

                if tile.name not in lineGeomMap:
                    tileGeom = self.tile_geom_map[tile.name]
                    tileLines = tileGeom.totalWireLines()
                    lineGeomMap[tile.name] = tileLines
                    totalWireLines += tileLines
                else:
                    totalWireLines += lineGeomMap[tile.name]

        return totalWireLines

    def saveToCSV(self, fileName: Path) -> None:
        """Save geometric information of the given fabric for the graphical frontend.

        Parameters
        ----------
        fileName : Path
            The path of the csv file
        """
        logger.info(
            f"Generating geometry csv file for {self.fabric.name} # file name: "
            f"{fileName}"
        )

        with fileName.open("w", newline="", encoding="utf-8") as file:
            writer = csvWriter(file)

            writer.writerows(
                [
                    ["PARAMS"],
                    ["GeneratorVersion"] + [GENERATOR_VERSION],
                    ["Name"] + [self.fabric.name],
                    ["Rows"] + [str(self.fabric.number_of_rows)],
                    ["Columns"] + [str(self.fabric.number_of_columns)],
                    ["Width"] + [str(self.width)],
                    ["Height"] + [str(self.height)],
                    ["Lines"] + [str(self.totalWireLines())],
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
                    [loc if loc is not None else "Null" for loc in self.tileLocs[i]]
                )
            writer.writerows([[], []])

            for tileName in sorted(self.tileNames):
                tileGeometry = self.tile_geom_map[tileName]
                tileGeometry.saveToCSV(writer)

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
                loc = self.tileLocs[i][j]
                if loc is None:
                    geometry += "Null".ljust(8) + "\t"
                else:
                    geometry += f"{str(loc).ljust(8)}\t "
            geometry += "\n"
        return geometry
