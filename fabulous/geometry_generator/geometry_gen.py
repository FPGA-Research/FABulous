"""Classes for geometry generation."""
# Copyright 2023 Heidelberg University
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from fabulous.fabric_definition.fabric import Fabric
from fabulous.geometry_generator.fabric_geometry import FabricGeometry


class GeometryGenerator:
    """Class to handle the generation of the geometry for a fabric.

    Parameters
    ----------
    fabric : Fabric
        The fabric object passed from the CSV definition files


    Attributes
    ----------
    fabric : Fabric
        The fabric object passed from the CSV definition files
    fabric_geometry : FabricGeometry
        The generated geometry object; set by `generate_geometry`
    """

    fabric: Fabric
    fabric_geometry: FabricGeometry

    def __init__(self, fabric: Fabric) -> None:
        self.fabric = fabric

    def generate_geometry(self, padding: int = 8) -> None:
        """Start the geometry generation for the given fabric.

        Creates a `FabricGeometry` object that contains the complete geometric
        layout of the fabric including all tiles, switch matrices, BELs,
        and interconnect wiring.

        Parameters
        ----------
        padding : int
            Padding used throughout the geometry, by default 8
        """
        self.fabric_geometry = FabricGeometry(self.fabric, padding)

    def save_to_csv(self, file_name: Path) -> None:
        """Save the generated geometry into a file specified by the given file name.

        Exports the complete fabric geometry data to a CSV file that can be
        imported into FABulator for visualization and analysis.

        Parameters
        ----------
        file_name : Path
            The path of the CSV file to create
        """
        self.fabric_geometry.save_to_csv(file_name)
