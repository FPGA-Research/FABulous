-- This VHDL was converted from Verilog using the
-- Icarus Verilog VHDL Code Generator 13.0 (devel) (s20221226-518-g94d9d1951)

library ieee;
  use ieee.std_logic_1164.all;
  use ieee.numeric_std.all;

-- Generated from Verilog module config_UART (config_UART.v:1)
--   ComRate = 217
--   DelayAfterStartBit = 1
--   EvalCommand = 5
--   GetBit0 = 2
--   GetBit1 = 3
--   GetBit2 = 4
--   GetBit3 = 5
--   GetBit4 = 6
--   GetBit5 = 7
--   GetBit6 = 8
--   GetBit7 = 9
--   GetCommand = 4
--   GetData = 6
--   GetID_00 = 1
--   GetID_AA = 2
--   GetID_FF = 3
--   GetStopBit = 10
--   HighNibble = 1
--   Idle = 0
--   LowNibble = 0
--   Mode = 0
--   TestFileChecksum = 326400
--   TimeToSendValue = 16776
--   WaitForStartBit = 0
--   Word0 = 0
--   Word1 = 1
--   Word2 = 2
--   Word3 = 3

entity config_UART is
  generic (
    ComRate : integer := 217;
    Mode    : integer := 0
  );
  port (
    CLK         : in    std_logic;
    ComActive   : out   std_logic;
    Command     : out   unsigned(7 downto 0);
    ReceiveLED  : out   std_logic;
    Rx          : in    std_logic;
    WriteData   : out   unsigned(31 downto 0);
    WriteStrobe : out   std_logic;
    resetn      : in    std_logic
  );
end entity config_UART;

-- Generated from Verilog module config_UART (config_UART.v:1)
--   ComRate = 217
--   DelayAfterStartBit = 1
--   EvalCommand = 5
--   GetBit0 = 2
--   GetBit1 = 3
--   GetBit2 = 4
--   GetBit3 = 5
--   GetBit4 = 6
--   GetBit5 = 7
--   GetBit6 = 8
--   GetBit7 = 9
--   GetCommand = 4
--   GetData = 6
--   GetID_00 = 1
--   GetID_AA = 2
--   GetID_FF = 3
--   GetStopBit = 10
--   HighNibble = 1
--   Idle = 0
--   LowNibble = 0
--   Mode = 0
--   TestFileChecksum = 326400
--   TimeToSendValue = 16776
--   WaitForStartBit = 0
--   Word0 = 0
--   Word1 = 1
--   Word2 = 2
--   Word3 = 3

architecture from_verilog of config_UART is

  function ASCII2HEX (
    ASCII : unsigned(7 downto 0)
  )
  return unsigned;

  signal ReceiveLED_Reg    : std_logic;
  signal WriteData_Reg     : unsigned(31 downto 0);
  signal WriteStrobe_Reg   : std_logic;
  signal ByteWriteStrobe   : std_logic;             -- Declared at config_UART.v:98
  signal CRCReg            : unsigned(19 downto 0); -- Declared at config_UART.v:104
  signal ComCount          : unsigned(11 downto 0); -- Declared at config_UART.v:63
  signal ComState          : unsigned(3 downto 0);  -- Declared at config_UART.v:68
  signal ComTick           : std_logic;             -- Declared at config_UART.v:64
  signal Command_Reg       : unsigned(7 downto 0);  -- Declared at config_UART.v:78
  signal Data_Reg          : unsigned(7 downto 0);  -- Declared at config_UART.v:79
  signal GetWordState      : unsigned(1 downto 0);  -- Declared at config_UART.v:94
  signal HexData           : unsigned(7 downto 0);  -- Declared at config_UART.v:60
  signal HexValue          : unsigned(4 downto 0);  -- Declared at config_UART.v:59
  signal HexWriteStrobe    : std_logic;             -- Declared at config_UART.v:61
  signal HighReg           : unsigned(3 downto 0);  -- Declared at config_UART.v:58
  signal ID_Reg            : unsigned(23 downto 0); -- Declared at config_UART.v:74
  signal LocalWriteStrobe  : std_logic;             -- Declared at config_UART.v:96
  signal PresentState      : unsigned(2 downto 0);  -- Declared at config_UART.v:89
  signal ReceiveState      : std_logic;             -- Declared at config_UART.v:57
  signal ReceivedByte      : unsigned(7 downto 0);  -- Declared at config_UART.v:81
  signal ReceivedWord      : unsigned(7 downto 0);  -- Declared at config_UART.v:69
  signal RxLocal           : std_logic;             -- Declared at config_UART.v:70
  signal Start_Reg         : unsigned(31 downto 0); -- Declared at config_UART.v:75
  signal TimeToSend        : std_logic;             -- Declared at config_UART.v:83
  signal TimeToSendCounter : unsigned(14 downto 0); -- Declared at config_UART.v:84
  signal tmp_ivl_10        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_13        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_15        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_18        : unsigned(31 downto 0); -- Temporary created at config_UART.v:437
  signal tmp_ivl_2         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_21        : unsigned(28 downto 0); -- Temporary created at config_UART.v:437
  signal tmp_ivl_22        : unsigned(31 downto 0); -- Temporary created at config_UART.v:88
  signal tmp_ivl_24        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_26        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_28        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_4         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_7         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_8         : std_logic;             -- Temporary created at config_UART.v:434
  signal b_counter         : unsigned(19 downto 0); -- Declared at config_UART.v:104
  signal blink             : unsigned(22 downto 0); -- Declared at config_UART.v:106

  -- Generated from function ASCII2HEX at config_UART.v:23

  function ASCII2HEX (
    ASCII : unsigned(7 downto 0)
  )
  return unsigned is

    variable ASCII2HEX_Result : unsigned(4 downto 0);

  begin

    case ASCII is

      when X"30" =>

        ASCII2HEX_Result := "00000";

      when X"31" =>

        ASCII2HEX_Result := "00001";

      when X"32" =>

        ASCII2HEX_Result := "00010";

      when X"33" =>

        ASCII2HEX_Result := "00011";

      when X"34" =>

        ASCII2HEX_Result := "00100";

      when X"35" =>

        ASCII2HEX_Result := "00101";

      when X"36" =>

        ASCII2HEX_Result := "00110";

      when X"37" =>

        ASCII2HEX_Result := "00111";

      when X"38" =>

        ASCII2HEX_Result := "01000";

      when X"39" =>

        ASCII2HEX_Result := "01001";

      when X"41" =>

        ASCII2HEX_Result := "01010";

      when X"61" =>

        ASCII2HEX_Result := "01010";

      when X"42" =>

        ASCII2HEX_Result := "01011";

      when X"62" =>

        ASCII2HEX_Result := "01011";

      when X"43" =>

        ASCII2HEX_Result := "01100";

      when X"63" =>

        ASCII2HEX_Result := "01100";

      when X"44" =>

        ASCII2HEX_Result := "01101";

      when X"64" =>

        ASCII2HEX_Result := "01101";

      when X"45" =>

        ASCII2HEX_Result := "01110";

      when X"65" =>

        ASCII2HEX_Result := "01110";

      when X"46" =>

        ASCII2HEX_Result := "01111";

      when X"66" =>

        ASCII2HEX_Result := "01111";

      when others =>

        ASCII2HEX_Result := "10000";

    end case;

    return ASCII2HEX_Result;

  end function ASCII2HEX;

begin

  ReceiveLED   <= ReceiveLED_Reg;
  WriteData    <= WriteData_Reg;
  WriteStrobe  <= WriteStrobe_Reg;
  Command      <= Command_Reg;
  tmp_ivl_10   <= tmp_ivl_7 xnor tmp_ivl_8;
  tmp_ivl_13   <= tmp_ivl_4 and tmp_ivl_10;
  tmp_ivl_15   <= tmp_ivl_2 or tmp_ivl_13;
  tmp_ivl_7    <= Command_Reg(7);
  ReceivedByte <= Data_Reg when tmp_ivl_15 = '1' else
                  HexData;
  tmp_ivl_18   <= tmp_ivl_21 & PresentState;
  tmp_ivl_24   <= '1' when tmp_ivl_18 = tmp_ivl_22 else
                  '0';
  ComActive    <= tmp_ivl_26 when tmp_ivl_24 = '1' else
                  tmp_ivl_28;
  tmp_ivl_2    <= '0';
  tmp_ivl_21   <= "00000000000000000000000000000";
  tmp_ivl_22   <= x"00000006";
  tmp_ivl_26   <= '1';
  tmp_ivl_28   <= '0';
  tmp_ivl_4    <= '1';
  tmp_ivl_8    <= '0';
  HexValue     <= ASCII2HEX(ReceivedWord);

  -- Generated from always process in L_hexmode (config_UART.v:293)
  process (CLK, resetn) is
  begin

    if ((not resetn) = '1') then
      ReceiveState   <= '1';
      HexData        <= x"00";
      HighReg        <= x"0";
      HexWriteStrobe <= '0';
    elsif rising_edge(CLK) then
      if (Resize(PresentState, 32) /= x"00000006") then
        ReceiveState <= '1';
      else
        if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
          if ((ReceiveState = '1') and (HexValue(4) = '0')) then
            ReceiveState <= '0';
          else -- Byte complete or not a hex digit
            ReceiveState <= '1';
          end if;
        end if;
      end if;
      if (((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (HexValue(4) = '0')) then
        if ((unsigned'("0000000000000000000000000000000") & ReceiveState) = x"00000001") then
          HighReg        <= HexValue(0 + 3 downto 0);
          HexWriteStrobe <= '0';
        else
          HexData        <= HighReg & HexValue(0 + 3 downto 0);
          HexWriteStrobe <= '1';
        end if;
      else
        HexWriteStrobe <= '0';
      end if;
    end if;

  end process;

  -- Generated from always process in config_UART (config_UART.v:108)
  p_sync : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        RxLocal <= '1';
      else
        RxLocal <= Rx;
      end if;
    end if;

  end process p_sync;

  -- Generated from always process in config_UART (config_UART.v:116)
  p_com_en : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        ComCount <= x"000";
        ComTick  <= '0';
      else
        if (Resize(ComState, 32) = x"00000000") then
          ComCount <= x"06C";
          ComTick  <= '0';
        else
          if (Resize(ComCount, 32) = x"00000000") then
            ComCount <= x"0D9";
            ComTick  <= '1';
          else
            ComCount <= ComCount - x"001";
            ComTick  <= '0';
          end if;
        end if;
      end if;
    end if;

  end process p_com_en;

  -- Generated from always process in config_UART (config_UART.v:135)
  p_com : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        ComState     <= x"0";
        ReceivedWord <= x"00";
        ID_Reg       <= x"000000";
        Start_Reg    <= x"00000000";
        Command_Reg  <= x"00";
      else

        case ComState is

          when X"0" =>

            if (RxLocal = '0') then
              ComState     <= x"1";
              ReceivedWord <= x"00";
            end if;

          when X"1" =>

            if (ComTick = '1') then
              ComState <= x"2";
            end if;

          when X"2" =>

            if (ComTick = '1') then
              ComState        <= x"3";
              ReceivedWord(0) <= RxLocal;
            end if;

          when X"3" =>

            if (ComTick = '1') then
              ComState        <= x"4";
              ReceivedWord(1) <= RxLocal;
            end if;

          when X"4" =>

            if (ComTick = '1') then
              ComState        <= x"5";
              ReceivedWord(2) <= RxLocal;
            end if;

          when X"5" =>

            if (ComTick = '1') then
              ComState        <= x"6";
              ReceivedWord(3) <= RxLocal;
            end if;

          when X"6" =>

            if (ComTick = '1') then
              ComState        <= x"7";
              ReceivedWord(4) <= RxLocal;
            end if;

          when X"7" =>

            if (ComTick = '1') then
              ComState        <= "1000";
              ReceivedWord(5) <= RxLocal;
            end if;

          when X"8" =>

            if (ComTick = '1') then
              ComState        <= "1001";
              ReceivedWord(6) <= RxLocal;
            end if;

          when X"9" =>

            if (ComTick = '1') then
              ComState        <= "1010";
              ReceivedWord(7) <= RxLocal;
            end if;

          when X"a" =>

            if (ComTick = '1') then
              ComState <= x"0";
            end if;

          when others =>

            null;

        end case;

        if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then

          case PresentState is

            when "001" =>

              ID_Reg(16 + 7 downto 16) <= ReceivedWord;

            when "010" =>

              ID_Reg(8 + 7 downto 8) <= ReceivedWord;

            when "011" =>

              ID_Reg(0 + 7 downto 0) <= ReceivedWord;

            when "100" =>

              Command_Reg <= ReceivedWord;

            when "110" =>

              Data_Reg <= ReceivedWord;

            when others =>

              null;

          end case;

        end if;
      end if;
    end if;

  end process p_com;

  -- Generated from always process in config_UART (config_UART.v:229)
  p_fsm : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        PresentState <= "000";
      else

        case PresentState is

          when "000" =>

            if ((Resize(ComState, 32) = x"00000000") and (RxLocal = '0')) then
              PresentState <= "001";
            end if;

          when "001" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "010";
              end if;
            end if;

          when "010" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "011";
              end if;
            end if;

          when "011" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "100";
              end if;
            end if;

          when "100" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "101";
              end if;
            end if;

          when "101" =>

            if ((ID_Reg = x"00AAFF") and ((Command_Reg(0 + 6 downto 0) = "0000001") or (Command_Reg(0 + 6 downto 0) = "0000010"))) then
              PresentState <= "110";
            else
              PresentState <= "000";
            end if;

          when "110" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            end if;

          when others =>

            null;

        end case;

      end if;
    end if;

  end process p_fsm;

  -- Generated from always process in config_UART (config_UART.v:326)
  p_checksum : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        CRCReg         <= x"4FB00";
        b_counter      <= x"4FB00";
        blink          <= "00000000000000000000000";
        ReceiveLED_Reg <= '0';
      else
        if (Resize(PresentState, 32) = x"00000004") then
          CRCReg    <= x"00000";
          b_counter <= x"00000";
        else
          if (False or (True and (Command_Reg(7) = '1'))) then
            if (((((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (HexValue(4) = '0')) and (Resize(PresentState, 32) = x"00000006")) and ((unsigned'("0000000000000000000000000000000") & ReceiveState) = x"00000000")) then
              CRCReg    <= CRCReg + Resize((HighReg & HexValue(0 + 3 downto 0)), 20);
              b_counter <= b_counter + x"00001";
            end if;
          else
            if (((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (Resize(PresentState, 32) = x"00000006")) then
              CRCReg    <= CRCReg + Resize(ReceivedWord, 20);
              b_counter <= b_counter + x"00001";
            end if;
          end if;
        end if;
        if (Resize(PresentState, 32) = x"00000006") then
          ReceiveLED_Reg <= '1';
        else
          if ((Resize(PresentState, 32) = x"00000000") and (CRCReg /= x"4FB00")) then
            ReceiveLED_Reg <= blink(22);
          else
            ReceiveLED_Reg <= '0';
          end if;
        end if;
        blink <= blink - "00000000000000000000001";
      end if;
    end if;

  end process p_checksum;

  -- Generated from always process in config_UART (config_UART.v:362)
  p_bus : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        LocalWriteStrobe <= '0';
        ByteWriteStrobe  <= '0';
      else
        if (Resize(PresentState, 32) = x"00000005") then
          LocalWriteStrobe <= '0';
        else
          if (((Resize(PresentState, 32) = x"00000006") and (Resize(ComState, 32) = x"0000000A")) and (ComTick = '1')) then
            LocalWriteStrobe <= '1';
          else
            LocalWriteStrobe <= '0';
          end if;
        end if;
        if (False or (True and (Command_Reg(7) = '0'))) then
          ByteWriteStrobe <= LocalWriteStrobe;
        else
          ByteWriteStrobe <= HexWriteStrobe;
        end if;
      end if;
    end if;

  end process p_bus;

  -- Generated from always process in config_UART (config_UART.v:386)
  p_wordmode : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        GetWordState    <= "00";
        WriteData_Reg   <= x"00000000";
        WriteStrobe_Reg <= '0';
      else
        if (Resize(PresentState, 32) = x"00000005") then
          GetWordState  <= "00";
          WriteData_Reg <= x"00000000";
        else

          case GetWordState is

            when "00" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(24 + 7 downto 24) <= ReceivedByte;
                GetWordState                    <= "01";
              end if;

            when "01" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(16 + 7 downto 16) <= ReceivedByte;
                GetWordState                    <= "10";
              end if;

            when "10" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(8 + 7 downto 8) <= ReceivedByte;
                GetWordState                  <= "11";
              end if;

            when "11" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(0 + 7 downto 0) <= ReceivedByte;
                GetWordState                  <= "00";
              end if;

            when others =>

              null;

          end case;

        end if;
        if ((ByteWriteStrobe = '1') and (Resize(GetWordState, 32) = x"00000003")) then
          WriteStrobe_Reg <= '1';
        else
          WriteStrobe_Reg <= '0';
        end if;
      end if;
    end if;

  end process p_wordmode;

  -- Generated from always process in config_UART (config_UART.v:439)
  p_timeout : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        TimeToSendCounter <= "100000110001000";
        TimeToSendCounter <= "000000000000000";
      else
        if ((Resize(PresentState, 32) = x"00000000") or (Resize(ComState, 32) = x"0000000A")) then
          TimeToSendCounter <= "100000110001000";
          TimeToSend        <= '0';
        else
          if (Resize(TimeToSendCounter, 32) > x"00000000") then
            TimeToSendCounter <= TimeToSendCounter - "000000000000001";
            TimeToSend        <= '0';
          else
            TimeToSendCounter <= TimeToSendCounter;
            TimeToSend        <= '1';
          end if;
        end if;
      end if;
    end if;

  end process p_timeout;

end architecture from_verilog;
